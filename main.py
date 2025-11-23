import ast
import json
import os
import tkinter as tk
from tkinter import filedialog, ttk, scrolledtext, messagebox
import copy


def get_params(node):
    params = []
    args = node.args
    pos_defaults = [None] * (len(args.args) - len(args.defaults)) + [
        ast.unparse(d) if d else None for d in args.defaults
    ]
    for i, arg in enumerate(args.args):
        param = {
            "name": arg.arg,
            "type": ast.unparse(arg.annotation) if arg.annotation else None,
            "default": pos_defaults[i]
        }
        params.append(param)
    if args.vararg:
        params.append({
            "name": f"*{args.vararg.arg}",
            "type": ast.unparse(args.vararg.annotation) if args.vararg.annotation else None,
            "default": None
        })
    kw_defaults = args.kw_defaults
    for i, arg in enumerate(args.kwonlyargs):
        default = ast.unparse(kw_defaults[i]) if kw_defaults[i] else None
        params.append({
            "name": arg.arg,
            "type": ast.unparse(arg.annotation) if arg.annotation else None,
            "default": default
        })
    if args.kwarg:
        params.append({
            "name": f"**{args.kwarg.arg}",
            "type": ast.unparse(args.kwarg.annotation) if args.kwarg.annotation else None,
            "default": None
        })
    return params


def parse_py_file(file_path):
    with open(file_path, 'r', encoding='utf-8') as f:
        code = f.read()
    lines = code.splitlines()
    try:
        tree = ast.parse(code, filename=file_path)
    except SyntaxError as e:
        line_no = e.lineno
        bad_line = lines[line_no - 1] if line_no <= len(lines) else ""
        messagebox.showerror(
            "Syntax Error",
            f"Error in {os.path.basename(file_path)}:\n"
            f"Line {line_no}: {e.text.strip() if e.text else ''}\n"
            f"→ '{bad_line}'\n"
            f"Problem: {e.msg}"
        )
        file_data = {
            "path": os.path.basename(file_path),
            "code_segments": [code],
            "elements": []
        }
        file_data["reconstructed_code"] = code
        file_data["code_map"] = {}
        return file_data

    module_nodes = [
        n for n in ast.iter_child_nodes(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    module_nodes.sort(key=lambda n: n.lineno)

    elements = []
    code_segments = []
    current_line = 1

    for node in module_nodes:
        start = current_line - 1
        end = node.lineno - 1
        segment = '\n'.join(lines[start:end]) if start < end else ''
        code_segments.append(segment)

        element = extract_element(node, lines)
        element["preceding_segment_index"] = len(code_segments) - 1
        elements.append(element)

        current_line = node.end_lineno + 1

    segment = '\n'.join(lines[current_line - 1:]) if current_line <= len(lines) else ''
    code_segments.append(segment)

    file_data = {"code_segments": code_segments, "elements": elements}
    file_data["reconstructed_code"] = reconstruct_file_content(file_data)
    file_data["code_map"] = build_code_map(file_data["elements"])
    return file_data


def extract_element(node, lines):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        stmt_lines = lines[node.lineno - 1:node.end_lineno]
        return {
            "type": "import",
            "statement": '\n'.join(stmt_lines),
            "start_line": node.lineno
        }

    is_async = isinstance(node, ast.AsyncFunctionDef)
    node_type = "function" if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else "class"

    elem = {
        "type": node_type,
        "name": node.name,
        "docstring": "",
        "code_segments": [],
        "nested_elements": [],
        "start_line": node.lineno
    }

    if node_type == "function":
        elem["params"] = get_params(node)
        elem["return_type"] = ast.unparse(node.returns) if node.returns else "None"
        elem["is_async"] = is_async
    else:
        elem["bases"] = [ast.unparse(b) for b in node.bases]

    # Extract docstring from AST
    doc_node = None
    if node.body:
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            elem["docstring"] = first.value.value
            doc_node = first

    current_line = node.lineno + 1
    code_segments = []
    nested_elements = []

    for body_node in node.body:
        if body_node is doc_node:
            current_line = body_node.end_lineno + 1
            continue

        start = current_line - 1
        end = body_node.lineno - 1
        segment = '\n'.join(lines[start:end]) if start < end else ''
        code_segments.append(segment)

        if isinstance(body_node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nested = extract_element(body_node, lines)
            nested["preceding_segment_index"] = len(code_segments) - 1
            nested_elements.append(nested)
        else:
            seg_lines = lines[body_node.lineno - 1:body_node.end_lineno]
            code_segments.append('\n'.join(seg_lines))

        current_line = body_node.end_lineno + 1

    final_segment = '\n'.join(lines[current_line - 1:node.end_lineno]) if current_line <= node.end_lineno else ''
    code_segments.append(final_segment)

    elem["code_segments"] = code_segments
    elem["nested_elements"] = nested_elements
    return elem


def build_directory_tree_json(project_path):
    tree = {"name": os.path.basename(project_path), "subdirs": [], "files": []}
    dir_map = {project_path: tree}

    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
        current_dir = dir_map.get(root, {"name": os.path.basename(root), "subdirs": [], "files": []})

        for f in sorted(files):
            if f.endswith('.py'):
                rel_path = os.path.relpath(os.path.join(root, f), project_path).replace('\\', '/')
                current_dir["files"].append(rel_path)

        for d in sorted(dirs):
            subdir_path = os.path.join(root, d)
            subdir = {"name": d, "subdirs": [], "files": []}
            current_dir["subdirs"].append(subdir)
            dir_map[subdir_path] = subdir

    return tree


def parse_project(project_path):
    data = {
        "dir_path": project_path,
        "directory_tree": build_directory_tree_json(project_path),
        "files": []
    }
    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
        for file in files:
            if file.endswith('.py'):
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, project_path).replace('\\', '/')
                file_data = parse_py_file(full_path)
                file_data["path"] = rel_path
                data["files"].append(file_data)
    return data


def build_class_relationships(file_data):
    tree = []

    def walk(elements, indent="", is_method=False):
        for elem in elements:
            if elem["type"] == "class":
                bases = ', '.join(elem["bases"]) if elem["bases"] else 'object'
                tree.append(f"{indent}Class {elem['name']} (inherits from {bases})")
                walk(elem["nested_elements"], indent + "    ", is_method=True)
            elif elem["type"] == "function":
                params = elem["params"]
                if is_method and params and params[0]["name"] == "self":
                    params = params[1:]
                params_str = ', '.join(
                    f"{p['name']}{': ' + p['type'] if p['type'] else ''}{'= ' + str(p['default']) if p['default'] else ''}"
                    for p in params
                )
                prefix = "async " if elem.get("is_async") else ""
                tree.append(f"{indent}├── {prefix}{elem['name']}({params_str}) -> {elem['return_type']}")
                walk(elem["nested_elements"], indent + "    ")

    walk(file_data["elements"])
    return '\n'.join(tree)


def reconstruct_element(elem, level=0):
    indent = '    ' * level
    lines = []

    if elem["type"] == "import":
        lines.append(elem["statement"])
    else:
        if elem["type"] == "function":
            params_str = ', '.join(
                f"{p['name']}{': ' + p['type'] if p['type'] else ''}{'= ' + str(p['default']) if p['default'] else ''}"
                for p in elem["params"]
            )
            return_type = f" -> {elem['return_type']}" if elem['return_type'] != "None" else ""
            prefix = "async " if elem.get("is_async") else ""
            header = f"{indent}{prefix}def {elem['name']}({params_str}){return_type}:"
        else:
            bases = ', '.join(elem["bases"]) if elem["bases"] else ''
            header = f"{indent}class {elem['name']}({bases}):"

        lines.append(header)

        # RECONSTRUCT DOCSTRING WITH TRIPLE QUOTES
        if elem["docstring"]:
            lines.append(indent + '    """')
            for line in elem["docstring"].split('\n'):
                lines.append(indent + '    ' + line)
            lines.append(indent + '    """')

        body_lines = []
        has_content = False
        for i, seg in enumerate(elem["code_segments"]):
            if seg.strip():
                body_lines.append(seg)
                has_content = True
            if i < len(elem["nested_elements"]):
                nested = reconstruct_element(elem["nested_elements"][i], level + 1)
                if nested:
                    body_lines.append(nested)
                    has_content = True
        if not has_content:
            body_lines.append(indent + "    pass")
        lines.extend(body_lines)

    return '\n'.join(lines)


def reconstruct_file_content(file_data):
    lines = []
    for i, seg in enumerate(file_data["code_segments"]):
        if seg:
            lines.append(seg)
        if i < len(file_data["elements"]):
            elem_str = reconstruct_element(file_data["elements"][i])
            if elem_str:
                lines.append(elem_str)
                lines.append("")  # Blank line between top-level elements
    return '\n'.join(lines)


def build_code_map(elements):
    map_ = {}

    def walk(elems, prefix=""):
        for elem in elems:
            if elem["type"] == "import":
                continue
            key = (prefix + "." + elem["name"]).lstrip(".")
            map_[key] = {
                "start_line": elem.get("start_line", -1),
                "code_segment_index": elem.get("preceding_segment_index", -1)
            }
            walk(elem.get("nested_elements", []), key)

    walk(elements)
    return map_


schema = {
    "type": "object",
    "properties": {
        "dir_path": {"type": "string"},
        "directory_tree": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "subdirs": {"type": "array", "items": {"$ref": "#"}},
                "files": {"type": "array", "items": {"type": "string"}}
            }
        },
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "code_segments": {"type": "array", "items": {"type": "string"}},
                    "elements": {"type": "array"},
                    "reconstructed_code": {"type": "string"},
                    "code_map": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "object",
                            "properties": {
                                "start_line": {"type": "integer"},
                                "code_segment_index": {"type": "integer"}
                            }
                        }
                    }
                },
                "required": ["path", "code_segments", "elements"]
            }
        }
    },
    "required": ["dir_path", "directory_tree", "files"]
}


def create_project_from_json(json_data, target_dir):
    os.makedirs(target_dir, exist_ok=True)

    def create_dirs(tree, path):
        for sub in tree["subdirs"]:
            sub_path = os.path.join(path, sub["name"])
            os.makedirs(sub_path, exist_ok=True)
            create_dirs(sub, sub_path)

    create_dirs(json_data["directory_tree"], target_dir)

    for file_data in json_data["files"]:
        file_path = os.path.join(target_dir, file_data["path"])
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(reconstruct_file_content(file_data))


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("Python Project Parser")
        self.output_data = None
        self.is_directory = False
        self.show_relationships = tk.BooleanVar(value=False)

        button_frame = tk.Frame(root)
        button_frame.pack(pady=10, fill=tk.X)

        tk.Button(button_frame, text="Open Directory", command=self.open_directory).pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="Open File", command=self.open_file).pack(side=tk.LEFT, padx=5)
        self.save_btn = tk.Button(button_frame, text="Project to JSON", command=self.save_output, state=tk.DISABLED)
        self.save_btn.pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="JSON to Project", command=self.json_to_project).pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="Exclude All Implementations", command=self.exclude_all).pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="Copy Structure", command=self.copy_structure_to_clipboard).pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="Help", command=self.show_help).pack(side=tk.LEFT, padx=5)
        tk.Button(button_frame, text="Exit", command=root.quit).pack(side=tk.LEFT, padx=5)

        self.file_select_frame = tk.Frame(root)
        tk.Label(self.file_select_frame, text="Select File:").pack(side=tk.LEFT, padx=5)
        self.file_combo = ttk.Combobox(self.file_select_frame, state="readonly")
        self.file_combo.bind("<<ComboboxSelected>>", self.update_display)
        self.file_combo.pack(side=tk.LEFT, padx=5)
        tk.Checkbutton(
            self.file_select_frame,
            text="Show Class/Function Relationships",
            variable=self.show_relationships,
            command=self.update_display
        ).pack(side=tk.LEFT, padx=5)

        tk.Label(root, text="JSON Output:").pack(anchor=tk.W, padx=10)
        self.text_display = scrolledtext.ScrolledText(root, wrap=tk.WORD, height=15)
        self.text_display.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
        self.text_display.config(state=tk.DISABLED)

        tk.Label(root, text="Structure/Relationships:").pack(anchor=tk.W, padx=10)

        self.tree_frame = tk.Frame(root)
        tk.Label(self.tree_frame, text="Select files (Ctrl+click) to exclude implementations in JSON.").pack(anchor=tk.W)
        self.tree = ttk.Treeview(self.tree_frame, selectmode='extended')
        self.tree.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)

        self.relationships_frame = tk.Frame(root)
        self.relationships_display = scrolledtext.ScrolledText(self.relationships_frame, wrap=tk.WORD, height=15)
        self.relationships_display.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
        self.relationships_display.config(state=tk.DISABLED)

    def show_help(self):
        messagebox.showinfo("Help", """Python Project Parser

1. Open Directory - Load full project
2. Open File - View single file
3. Project to JSON - Save structured JSON
4. JSON to Project - Perfect reconstruction
5. Exclude All - Strip implementations
6. Copy Structure - Copy tree to clipboard""")

    def open_directory(self):
        path = filedialog.askdirectory()
        if path:
            self.output_data = parse_project(path)
            self.is_directory = True
            self.file_select_frame.pack(pady=5)
            paths = [f["path"] for f in self.output_data["files"]]
            self.file_combo['values'] = paths
            if paths: self.file_combo.current(0)
            self.populate_treeview()
            self.relationships_frame.pack_forget()
            self.tree_frame.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
            self.update_display()
            self.save_btn.config(state=tk.NORMAL)

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("Python files", "*.py")])
        if path:
            file_data = parse_py_file(path)
            file_data["path"] = os.path.basename(path)
            self.output_data = {
                "dir_path": os.path.dirname(path),
                "directory_tree": {"name": os.path.basename(path), "subdirs": [], "files": [file_data["path"]]},
                "files": [file_data]
            }
            self.is_directory = False
            self.file_select_frame.pack_forget()
            self.tree_frame.pack_forget()
            self.relationships_frame.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
            self.display_json(file_data)
            self.display_relationships(build_class_relationships(file_data))
            self.save_btn.config(state=tk.NORMAL)

    def populate_treeview(self):
        self.tree.delete(*self.tree.get_children())
        tree = self.output_data["directory_tree"]
        root_iid = self.tree.insert("", "end", text=tree["name"] + "/", values=("dir",))
        for f in tree["files"]:
            self.tree.insert(root_iid, "end", text=os.path.basename(f), values=("file", f))
        for sub in tree["subdirs"]:
            self._add_subdir(sub, root_iid, "")

    def _add_subdir(self, node, parent_iid, base_path):
        rel_path = os.path.join(base_path, node["name"]).replace("\\", "/")
        dir_iid = self.tree.insert(parent_iid, "end", text=node["name"] + "/", values=("dir",))
        for f in node["files"]:
            self.tree.insert(dir_iid, "end", text=os.path.basename(f), values=("file", f))
        for sub in node["subdirs"]:
            self._add_subdir(sub, dir_iid, rel_path)

    def update_display(self, event=None):
        if not self.is_directory or not self.output_data: return
        path = self.file_combo.get()
        for f in self.output_data["files"]:
            if f["path"] == path:
                self.display_json(f)
                if self.show_relationships.get():
                    self.tree_frame.pack_forget()
                    self.relationships_frame.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
                    self.display_relationships(build_class_relationships(f))
                else:
                    self.relationships_frame.pack_forget()
                    self.tree_frame.pack(pady=5, padx=10, fill=tk.BOTH, expand=True)
                break

    def display_json(self, data):
        self.text_display.config(state=tk.NORMAL)
        self.text_display.delete(1.0, tk.END)
        self.text_display.insert(tk.END, json.dumps(data, indent=4))
        self.text_display.config(state=tk.DISABLED)

    def display_relationships(self, text):
        self.relationships_display.config(state=tk.NORMAL)
        self.relationships_display.delete(1.0, tk.END)
        self.relationships_display.insert(tk.END, text)
        self.relationships_display.config(state=tk.DISABLED)

    def exclude_all(self):
        if not self.is_directory or not self.output_data:
            return
        file_iids = []
        root_iids = self.tree.get_children()
        if not root_iids:
            return
        root = root_iids[0]

        def collect(iid):
            item = self.tree.item(iid)
            values = item.get("values", ())
            if len(values) >= 2 and values[0] == "file":
                file_iids.append(iid)
            for child in self.tree.get_children(iid):
                collect(child)

        collect(root)
        if file_iids:
            self.tree.selection_set(file_iids)

    def copy_structure_to_clipboard(self):
        if not self.is_directory or not self.output_data:
            messagebox.showinfo("Info", "Please open a directory first!")
            return
        structure = self._generate_tree_text(self.output_data["directory_tree"])
        self.root.clipboard_clear()
        self.root.clipboard_append(structure)
        messagebox.showinfo("Copied!", f"Project structure copied to clipboard!\n\n{structure[:200]}...")

    def _generate_tree_text(self, tree_node, prefix="", is_last=True):
        lines = []
        connector = "└── " if is_last else "├── "
        lines.append(f"{prefix}{connector}{tree_node['name']}/")
        new_prefix = prefix + ("    " if is_last else "│   ")
        for i, file in enumerate(sorted(tree_node.get('files', []))):
            is_last_file = i == len(tree_node.get('files', [])) - 1
            file_connector = "└── " if is_last_file else "├── "
            lines.append(f"{new_prefix}{file_connector}{os.path.basename(file)}")
        subdirs = sorted(tree_node.get('subdirs', []), key=lambda x: x['name'])
        for i, subdir in enumerate(subdirs):
            is_last_dir = i == len(subdirs) - 1
            lines.append(self._generate_tree_text(subdir, new_prefix, is_last_dir))
        return '\n'.join(lines)

    def save_output(self):
        if not self.output_data: return
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not path: return

        data = copy.deepcopy(self.output_data)

        if self.is_directory:
            selected = []
            for iid in self.tree.selection():
                item = self.tree.item(iid)
                values = item.get("values", ())
                if len(values) >= 2 and values[0] == "file":
                    selected.append(values[1])

            def clear_impl(elements):
                for e in elements:
                    if "code_segments" in e:
                        e["code_segments"] = ["" for _ in e["code_segments"]]
                    clear_impl(e.get("nested_elements", []))

            for f in data["files"]:
                if f["path"] in selected:
                    clear_impl(f["elements"])
                    f["code_segments"] = ["" for _ in f["code_segments"]]
                    # Update reconstructed_code after clearing
                    f["reconstructed_code"] = reconstruct_file_content(f)
                    # Code map remains as is, or regenerate if needed
                    f["code_map"] = build_code_map(f["elements"])

        metadata = {
            "description": "This JSON represents a parsed Python project, including directory structure and code elements broken down via AST. Use the 'files' array to access code; reconstruct files by interleaving 'code_segments' with 'elements' recursively.",
            "reconstruction_guide": "For each file in 'project.files': Interleave code_segments[i] with reconstructed elements[i], where elements are rebuilt from headers, docstrings, and nested code_segments. See 'schema' for types.",
            "usage_tips": [
                "To load into context: Parse 'files' and concatenate reconstructed code.",
                "Code is in 'code_segments' (raw lines) and 'elements.code_segments' (body code)."
            ]
        }

        with open(path, 'w', encoding='utf-8') as f:
            json.dump({"schema": schema, "metadata": metadata, "project": data}, f, indent=4)

    def json_to_project(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path: return
        target = filedialog.askdirectory()
        if not target: return

        with open(path, 'r', encoding='utf-8') as f:
            full = json.load(f)
        data = full.get("project", full)
        create_project_from_json(data, target)

        self.output_data = parse_project(target)
        self.is_directory = True
        self.file_select_frame.pack(pady=5)
        paths = [f["path"] for f in self.output_data["files"]]
        self.file_combo['values'] = paths
        if paths: self.file_combo.current(0)
        self.populate_treeview()
        self.update_display()
        self.save_btn.config(state=tk.NORMAL)


if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()