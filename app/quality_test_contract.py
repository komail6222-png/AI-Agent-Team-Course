"""Generation-only structural checks for independent backend tests; never execute provider source."""
import ast

ISOLATION_FIXTURE = '''
# Platform-owned setup, added before initial test acceptance; assertions remain Quality-authored.
@pytest.fixture(autouse=True)
def _platform_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
'''


def prepare_backend_tests(source):
    """Compile new drafts only. Never apply to already accepted/replayed test bytes."""
    tree=ast.parse(source)
    reserved='_platform_working_directory'
    if any((isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name==reserved)
           or (isinstance(node,ast.Name) and node.id==reserved) for node in ast.walk(tree)):
        raise ValueError('Independent test draft uses a reserved platform fixture name')
    has_pytest=any(isinstance(node,ast.Import) and any(alias.name=='pytest' and alias.asname is None
                   for alias in node.names) for node in tree.body)
    return source+'\n'+('' if has_pytest else 'import pytest\n')+ISOLATION_FIXTURE


def _isolated(function):
    names={arg.arg for arg in function.args.args}
    return {'tmp_path','monkeypatch'}<=names and any(
        isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
        and isinstance(node.func.value,ast.Name) and node.func.value.id=='monkeypatch'
        and node.func.attr=='chdir' and node.args and isinstance(node.args[0],ast.Name)
        and node.args[0].id=='tmp_path' for node in ast.walk(function))


def validate_backend_test_contract(source):
    tree=ast.parse(source)
    functions=[node for node in ast.walk(tree) if isinstance(node,ast.FunctionDef)]
    autouse=any(_isolated(function) and any(
        isinstance(decorator,ast.Call) and isinstance(decorator.func,ast.Attribute)
        and isinstance(decorator.func.value,ast.Name) and decorator.func.value.id=='pytest'
        and decorator.func.attr=='fixture' and any(keyword.arg=='autouse' and
            isinstance(keyword.value,ast.Constant) and keyword.value.value is True for keyword in decorator.keywords)
        for decorator in function.decorator_list) for function in functions)
    tests=[function for function in functions if function.name.startswith('test_')]
    if not tests or not (autouse or all(_isolated(function) for function in tests)):
        raise ValueError('Independent tests must isolate each test with tmp_path and monkeypatch.chdir(tmp_path), using an autouse fixture or both fixtures in every test')
    for function in tests:
        responses=set()
        for node in ast.walk(function):
            if isinstance(node,ast.Assign) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id=='request':
                for target in node.targets:
                    if isinstance(target,(ast.Tuple,ast.List)) and len(target.elts)==2 and isinstance(target.elts[1],ast.Name):
                        responses.add(target.elts[1].id)
        for node in ast.walk(function):
            if not isinstance(node,ast.Assert) or not isinstance(node.test,ast.Compare):
                continue
            values=[node.test.left,*node.test.comparators]
            for left,operator,right in zip(values,node.test.ops,values[1:]):
                if not isinstance(operator,ast.Eq):
                    continue
                if any(isinstance(name,ast.Name) and name.id in responses and isinstance(empty,ast.Dict) and not empty.keys
                       for name,empty in ((left,right),(right,left))):
                    raise ValueError('An empty approved expected object imposes no response equality constraint; check status and required fields instead of asserting the whole response equals an empty object')
