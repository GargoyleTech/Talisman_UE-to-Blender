"""Structural recognition of the Niagara persistent-ID reverse-map write.

This recognizes one optional side effect, not an entire shader. Callers must
still validate the shader's persistent-ID allocation and all other effects.
"""


def _opcode(inst):
    return inst["opcode"].lower().split("(", 1)[0]


def _register(operand):
    return operand.get("register", "").casefold()


def has_equivalent_id_load_dependency(lifted, id_name="Niagara.ID.Index"):
    """Detect another output depending on a separately lifted identical ID load.

    Only compare fully understood address expressions. Failure to match is not
    proof of independence: callers must retain their other authorization checks.
    """
    nodes = {node["id"]: node for node in lifted["nodes"]}
    captures = lifted["captures"]
    source = nodes.get(captures.get(id_name), {})

    def address(index):
        node = nodes[index]
        op = node.get("op")
        if op == "register":
            return (op, node.get("register"))
        if op == "literal":
            return (op, node.get("text"))
        if op not in {"mov", "iadd", "imad", "imul", "and", "or", "xor", "ishl", "ishr", "ushr",
                      "negate", "ieq", "select_nonzero"}:
            return None
        args = [address(arg) for arg in node.get("args", [])]
        return (op, tuple(args)) if args and all(arg is not None for arg in args) else None

    def load(node):
        if (node.get("op") != "unsupported_instruction" or node.get("opcode", "").lower() != "ld"
                or node.get("component") not in {"x", "y", "z", "w"} or node.get("resource_modifiers")
                or not node.get("binding") or not node.get("args")):
            return None
        args = [address(arg) for arg in node["args"]]
        if any(arg is None for arg in args):
            return None
        return (node["binding"], node.get("descriptor_index"), node["component"], tuple(args))

    key = load(source)
    if key is None:
        return False
    stack = [root for name, root in captures.items() if name != id_name]
    seen = set()
    while stack:
        index = stack.pop()
        if index in seen:
            continue
        seen.add(index)
        node = nodes[index]
        if load(node) == key:
            return True
        stack.extend(node.get("args", []))
    return False


def is_id_index_map_store(effect, lifted, program):
    """Prove that *effect* writes the recognized ID-to-compacted-index map.

    The map is write-only in this shader and uses the signed integer U3 UAV.
    This conservative matcher returns False whenever the required evidence is
    missing. The caller must separately authorize omitting the map externally.
    """
    nodes = {node["id"]: node for node in lifted["nodes"]}
    instructions = program["instructions"]
    inst = next((item for item in instructions if item["line"] == effect.get("line")), None)
    if (inst is None or _opcode(inst) != "store_uav_typed"
            or len(inst["operands"]) != 3 or len(effect.get("args", [])) != 2
            or effect.get("predicates")):
        return False
    target = inst["operands"][0]
    if (_register(target) != "u3" or target.get("index") != "[3]"
            or target.get("components") != "xyzw" or target.get("role") != "memory_write"):
        return False
    declarations = []
    for item in instructions:
        for operand in item["operands"]:
            if _register(operand) != "u3":
                continue
            if operand.get("role") == "declaration":
                declarations.append((item, operand))
            elif item is not inst:
                return False
    if (len(declarations) != 1 or _opcode(declarations[0][0]) != "dcl_uav_typed_buffer"
            or declarations[0][1].get("type_annotation", "").replace(" ", "").lower()
            != "(sint,sint,sint,sint)" or declarations[0][1].get("index") != "[3:3]"):
        return False
    captured = lifted.get("captures", {})
    id_node = captured.get("Niagara.ID.Index")
    alive = captured.get("niagara__alive")
    address = nodes.get(effect["args"][0], {})
    parts = address.get("args", [])
    if address.get("op") != "movc" or len(parts) != 3 or parts[1] != id_node or id_node is None:
        return False
    invalid = nodes.get(parts[2], {})
    if invalid.get("op") != "literal":
        return False
    try:
        if int(invalid["text"], 0) & 0xffffffff != 0xffffffff:
            return False
    except (ValueError, KeyError, TypeError):
        return False
    # The survivor can be the predicate itself or its low-bit mask.
    survivor = nodes.get(alive, {})
    if alive != parts[0]:
        args = survivor.get("args", [])
        if survivor.get("op") != "and" or len(args) != 2 or parts[0] not in args:
            return False
        mask = nodes.get(args[1] if args[0] == parts[0] else args[0], {})
        try:
            if mask.get("op") != "literal" or int(mask["text"], 0) != 1:
                return False
        except (ValueError, KeyError, TypeError):
            return False
    # Compaction's final rank consists of the dispatch base plus the three
    # group prefix sums. Validate the operands, not register names or lines.
    current = effect["args"][1]
    for resource in ("g0", "g1", "g2"):
        node = nodes.get(current, {})
        args = node.get("args", [])
        if node.get("op") != "iadd" or len(args) != 2:
            return False
        def is_load(node_id):
            value = nodes.get(node_id, {})
            return (value.get("op") == "unsupported_instruction"
                    and value.get("opcode", "").lower() == "ld_structured"
                    and any(nodes.get(a, {}).get("register") == resource + ".x"
                            for a in value.get("args", [])))
        matches = [i for i, arg in enumerate(args) if is_load(arg)]
        if len(matches) != 1:
            return False
        current = args[1 - matches[0]]
    base = nodes.get(current, {})
    return (base.get("op") == "unsupported_instruction"
            and base.get("opcode", "").lower() == "ld_raw"
            and any(nodes.get(a, {}).get("register") == "g3.x" for a in base.get("args", [])))


def is_spawn_free_list_load(lifted, program):
    """Recognize the GPU free-list lookup at the spawn dispatch index.

    This only establishes allocation shape. The caller must independently
    authorize the program and check that IDs do not influence other outputs.
    """
    nodes = {node['id']: node for node in lifted['nodes']}
    node = nodes.get(lifted.get('captures', {}).get('Niagara.ID.Index'), {})
    binding = node.get('binding') or ''
    slot = binding.removeprefix('t')
    if (node.get('op') != 'unsupported_instruction' or node.get('opcode', '').lower() != 'ld'
            or binding != 't' + slot or not slot.isdecimal() or node.get('descriptor_index') != f'[{slot}]'
            or node.get('component') != 'x' or node.get('resource_modifiers')
            or len(node.get('args', [])) != 4 or len(set(node['args'])) != 1):
        return False
    instructions = program['instructions']
    uses = [(i, o) for i in instructions for o in i.get('operands', []) if _register(o) == binding]
    declarations = [(i, o) for i, o in uses if o.get('role') == 'declaration']
    if (len(declarations) != 1 or len(uses) != 2
            or _opcode(declarations[0][0]) != 'dcl_resource_buffer'
            or declarations[0][1].get('index') != f'[{slot}:{slot}]'
            or declarations[0][1].get('type_annotation', '').replace(' ', '').lower() != '(sint,sint,sint,sint)'):
        return False

    def match(index, spec):
        n = nodes.get(index, {})
        if isinstance(spec, str):
            return n.get('op') == 'register' and n.get('register') == spec
        op, *expected = spec
        if op == 'literal':
            try:
                return n.get('op') == op and int(n['text'], 0) & 0xffffffff == expected[0]
            except (KeyError, ValueError, TypeError):
                return False
        args = n.get('args', [])
        return n.get('op') == op and len(args) == len(expected) and all(
            match(arg, child) for arg, child in zip(args, expected))

    existing_branch = ('select_nonzero', ('ieq', 'cb0[0][22].z', ('literal', 0xffffffff)),
                       ('mov', ('literal', 0)), ('mov', 'vniagaraexistingcount.x'))
    existing_movc = ('movc', ('ieq', 'cb0[0][22].z', ('literal', 0xffffffff)),
                     ('literal', 0), ('mov', 'vniagaraexistingcount.x'))
    dispatch = ('iadd', ('imad', 'vthreadid.y', 'cb0[0][9].z', 'vthreadid.x'), 'cb0[0][20].y')
    return any(
        match(node['args'][0], ('iadd', ('negate', existing), dispatch))
        for existing in (existing_branch, existing_movc)
    )
