from pathlib import Path

from cfnlint.decode import cfn_yaml

TEMPLATE = Path(__file__).parents[1] / "template.yaml"


def test_every_function_names_its_code_folder():
    # "aws cloudformation package" ignores CodeUri under Globals and would upload
    # the whole backend folder, where Lambda cannot find the handlers.
    resources = cfn_yaml.load(str(TEMPLATE))["Resources"]
    functions = [r["Properties"] for r in resources.values() if r["Type"] == "AWS::Serverless::Function"]
    assert functions
    for function in functions:
        module = function["Handler"].split(".")[0]
        assert (TEMPLATE.parent / function.get("CodeUri", ".") / f"{module}.py").is_file()
