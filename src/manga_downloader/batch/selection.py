"""Выбор глав для всей очереди с независимыми флажками каждой манги."""
from prompt_toolkit.application import Application
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import is_done
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import ConditionalContainer, HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl, UIContent, UIControl
from questionary import Choice, Question, Separator
from questionary.constants import DEFAULT_SELECTED_POINTER, INDICATOR_SELECTED, INDICATOR_UNSELECTED
from questionary.styles import merge_styles_default


class ChapterSelection:
    def __init__(self, prepared, total):
        self.groups = {}
        self.volumes = {}
        self.expanded = set()
        self.counts = {}
        self.children = {}
        self.parents = {}
        self.checked = set()
        for url, item in prepared.items():
            root = (url, None, None)
            if total == 1:
                self.expanded.add((url,))
            self.counts[root] = 0
            rows = self.groups[url] = [
                Choice(f"[{item.index}/{total}] {item.title}" if total > 1 else item.title, value=(url,)),
                Separator(url),
                Choice("Выбрать все", value=root),
            ]
            self.children[root] = set()
            self.parents[url] = [root]
            for volume, chapters in item.volumes.items():
                parent = (url, volume, None)
                header = (url, volume)
                rows.append(Choice(f"Том {volume}", value=header))
                contents = self.volumes[header] = [Choice("Выбрать все главы", value=parent)]
                self.counts[parent] = 0
                self.parents[url].append(parent)
                self.children[parent] = set()
                for chapter in chapters:
                    key = (url, volume, chapter)
                    contents.append(Choice(f"Глава {chapter}", value=key))
                    self.children[parent].add(key)
                self.children[root].update(self.children[parent])
        self.cursor = 0
        self._visible_rows()

    def _visible_rows(self):
        self.choices = []
        self.starts = {}
        for url, rows in self.groups.items():
            self.starts[(url,)] = len(self.choices)
            self.choices.extend(rows[:3])  # Заголовок, ссылка и «Выбрать все».
            if (url,) in self.expanded:
                for row in rows[3:]:
                    self.starts[row.value] = len(self.choices)
                    self.choices.append(row)
                    if row.value in self.expanded:
                        self.choices.extend(self.volumes[row.value])

    @property
    def current(self):
        return self.choices[self.cursor].value

    def move(self, step):
        self.cursor = (self.cursor + step) % len(self.choices)
        if isinstance(self.choices[self.cursor], Separator):
            self.cursor = (self.cursor + step) % len(self.choices)

    @property
    def current_group(self):
        key = self.current
        return key[:1] if len(key) == 1 or key[1] is None else key[:2]

    def expand(self):
        group = self.current_group
        if group not in self.expanded:
            self.expanded.add(group)
            self._visible_rows()

    def collapse(self):
        group = self.current_group
        if group in self.expanded:
            self.expanded.remove(group)
            self._visible_rows()
        else:
            group = group[:1]
        self.cursor = self.starts[group]

    def toggle(self, key):
        if len(key) == 1:  # Заголовок манги.
            return
        if len(key) == 2:  # Заголовок тома действует как «Выбрать все главы».
            key = (*key, None)
        leaves = self.children.get(key, {key})
        if key in self.checked:
            self.checked.difference_update(leaves)
        else:
            self.checked.update(leaves)
        url, volume, _ = key
        root = (url, None, None)
        parents = self.parents[url] if volume is None else [(url, volume, None), root]
        for parent in parents:
            self.counts[parent] = len(self.children[parent] & self.checked)
            if self.counts[parent] == len(self.children[parent]):
                self.checked.add(parent)
            else:
                self.checked.discard(parent)

    def result(self):
        selected = {url: set() for url in self.groups}
        for url, volume, chapter in self.checked:
            if chapter is not None:
                selected[url].add((volume, chapter))
        return selected


class ChapterControl(UIControl):
    """Форматируем только строки, запрошенные окном терминала."""

    def __init__(self, tree):
        self.tree = tree

    def is_focusable(self):
        return True

    def preferred_height(self, width, max_available_height, wrap_lines, get_line_prefix):
        return min(len(self.tree.choices), max_available_height)

    def create_content(self, width, height):
        return UIContent(get_line=self.line, line_count=len(self.tree.choices),
                         cursor_position=Point(x=0, y=self.tree.cursor), show_cursor=False)

    def line(self, index):
        tree = self.tree
        row = tree.choices[index]
        focused = index == tree.cursor
        pointer = ("class:pointer", f" {DEFAULT_SELECTED_POINTER} ") if focused else ("", "   ")
        if isinstance(row, Separator):
            return [pointer, ("class:separator", row.title)]
        if len(row.value) < 3:
            indicator = "[-]" if row.value in tree.expanded else "[+]"
            parent = (row.value[0], None, None) if len(row.value) == 1 else (*row.value, None)
            indent = "" if len(row.value) == 1 else "  "
            total = len(tree.children[parent])
            label = f"{indent}{indicator} ({tree.counts[parent]}/{total}) {row.title}"
            return [pointer, ("class:highlighted" if focused else "class:question", label)]
        checked = row.value in tree.checked
        marker = INDICATOR_SELECTED if checked else INDICATOR_UNSELECTED
        style = "class:selected" if checked else "class:text"
        if row.value[1] is None:
            indent = ""
        else:
            indent = "    " if row.value[2] is None else "      "
        return [pointer, (style, indent + marker + " "), ("class:highlighted" if focused else style, row.title)]


def select_batch(prepared, total, style):
    tree = ChapterSelection(prepared, total)
    control = ChapterControl(tree)
    bindings = KeyBindings()
    confirmed = False

    @bindings.add("up")
    @bindings.add("down")
    def move(event):
        tree.move(1 if event.key_sequence[0].key == "down" else -1)

    @bindings.add("left")
    def collapse(event):
        tree.collapse()

    @bindings.add("right")
    def expand(event):
        tree.expand()

    @bindings.add(" ")
    def toggle(event):
        tree.toggle(tree.current)

    @bindings.add("enter")
    def confirm(event):
        nonlocal confirmed
        confirmed = True
        event.app.exit(result=tree.result())

    @bindings.add("c-c")
    @bindings.add("c-q")
    def cancel(event):
        event.app.exit(exception=KeyboardInterrupt)

    def prompt():
        if confirmed:
            return [("class:answer", "Выбор глав подтверждён.")]
        title = tree.groups[tree.current[0]][0].title
        return [
            ("class:qmark", "? "),
            ("class:question", f"Выберите главы {title}\n"),
            ("class:instruction", "↑↓ строка · → раскрыть · ← свернуть/к заголовку · Пробел выбор · Enter подтвердить"),
        ]

    layout = Layout(HSplit([
        Window(FormattedTextControl(prompt), wrap_lines=True, dont_extend_height=True),
        ConditionalContainer(Window(control, dont_extend_height=True), filter=~is_done),
    ]), focused_element=control)
    app = Application(layout=layout, key_bindings=bindings, style=merge_styles_default([style]))
    return Question(app).unsafe_ask()
