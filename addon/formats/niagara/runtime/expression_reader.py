"""Inspect packed Niagara IR without materializing Blender nodes."""


class ExpressionReader:
    def __init__(self, expressions):
        self.expressions = expressions

    def resolve(self, value):
        seen = set()
        while isinstance(value, dict) and set(value) == {'ref'}:
            index = value['ref']
            if type(index) is not int or not 0 <= index < len(self.expressions) or index in seen:
                raise ValueError('Invalid expression reference')
            seen.add(index)
            value = self.expressions[index]
        return value

    def operands(self, value, operation, count=2):
        value = self.resolve(value)
        if (isinstance(value, dict) and set(value) == {'op', 'args'} and value['op'] == operation
                and isinstance(value['args'], list) and len(value['args']) == count):
            return value['args']
        return None

    def require(self, value, operation, count=2):
        args = self.operands(value, operation, count)
        if args is None:
            raise ValueError(f'Expected {operation} with {count} operands')
        return args

    def validate(self, value):
        """Check every reachable reference before replacing a matched subtree."""
        active, done = set(), set()

        def visit(item):
            if isinstance(item, dict):
                if set(item) == {'ref'}:
                    index = item['ref']
                    if type(index) is not int or not 0 <= index < len(self.expressions) or index in active:
                        raise ValueError('Invalid expression reference')
                    if index not in done:
                        active.add(index)
                        visit(self.expressions[index])
                        active.remove(index)
                        done.add(index)
                else:
                    for child in item.values():
                        visit(child)
            elif isinstance(item, list):
                for child in item:
                    visit(child)

        visit(value)
