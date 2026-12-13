"""Выбор глав для всей очереди с независимыми флажками каждой манги."""
from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from questionary import Choice, Question, Separator
from questionary.prompts.common import InquirerControl, create_inquirer_layout
from questionary.styles import merge_styles_default


class ChapterSelection:
    def __init__(self, prepared, total):
        self.choices = []
        self.starts = {}
        self.children = {}
        self.parents = {}
        self.checked = set()
        for url, item in prepared.items():
            self.choices.append(Separator(f"── [{item.index}/{total}] {item.title}"))
            self.choices.append(Separator(url))
            self.starts[url] = len(self.choices)
            root = (url, None, None)
            self.choices.append(Choice("Выбрать все", value=root))
            self.children[root] = set()
            self.parents[url] = [root]
            for volume, chapters in item.volumes.items():
                parent = (url, volume, None)
                self.choices.append(Choice(f"  Том {volume}", value=parent))
                self.parents[url].append(parent)
                self.children[parent] = set()
                for chapter in chapters:
                    key = (url, volume, chapter)
                    self.choices.append(Choice(f"      Глава {chapter}", value=key))
                    self.children[parent].add(key)
                self.children[root].update(self.children[parent])

    def toggle(self, key):
        leaves = self.children.get(key, {key})
        if key in self.checked:
            self.checked.difference_update(leaves)
        else:
            self.checked.update(leaves)
        for parent in self.parents[key[0]]:
            if self.children[parent] <= self.checked:
                self.checked.add(parent)
            else:
                self.checked.discard(parent)

    def result(self):
        selected = {url: set() for url in self.starts}
        for url, volume, chapter in self.checked:
            if chapter is not None:
                selected[url].add((volume, chapter))
        return selected


def select_batch(prepared, total, style):
    # Используем список questionary без глобальных команд выбора и инверсии.
    tree = ChapterSelection(prepared, total)
    control = InquirerControl(tree.choices, None)
    control.selected_options = tree.checked
    bindings = KeyBindings()
    urls = list(tree.starts)

    @bindings.add("up")
    @bindings.add("down")
    def move(event):
        step = control.select_next if event.key_sequence[0].key == "down" else control.select_previous
        step()
        while not control.is_selection_valid():
            step()

    @bindings.add("left")
    @bindings.add("right")
    def jump(event):
        direction = 1 if event.key_sequence[0].key == "right" else -1
        index = urls.index(control.get_pointed_at().value[0])
        control.pointed_at = tree.starts[urls[(index + direction) % len(urls)]]

    @bindings.add(" ")
    def toggle(event):
        tree.toggle(control.get_pointed_at().value)

    @bindings.add("enter")
    def confirm(event):
        control.is_answered = True
        event.app.exit(result=tree.result())

    @bindings.add("c-c")
    @bindings.add("c-q")
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt)

    def prompt():
        if control.is_answered:
            return [("class:answer", "Выбор глав подтверждён.")]
        item = prepared[control.get_pointed_at().value[0]]
        return [
            ("class:qmark", "? "),
            ("class:question", f"Выберите главы [{item.index}/{total}] {item.title}\n"),
            ("class:instruction", "↑↓ — строка, ←→ — манга, пробел — отметить или снять, Enter — подтвердить"),
        ]

    layout = create_inquirer_layout(control, prompt)
    app = Application(layout=layout, key_bindings=bindings, style=merge_styles_default([style]))
    return Question(app).unsafe_ask()
