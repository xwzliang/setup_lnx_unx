"""Plan and run explicit package-owned workflows. Planning never executes code."""
import os
import re
import shlex
import shutil
import subprocess
import sys

from . import configuration, managers, python_env
from .catalog import ROOT, SYSTEMS, SetupError, local_path

ACTIONS = ("install", "configure", "run", "remove")
INTERPRETERS = {"bash", "sh", "python3", "node"}


def validate_recipes(item, root):
    recipes = item.get("recipes", {})
    defaults = item.get("defaults", {})
    if not isinstance(recipes, dict) or not isinstance(defaults, dict):
        raise ValueError("recipes and defaults must be objects")
    for name, recipe in recipes.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or not isinstance(recipe, dict):
            raise ValueError("recipe identifiers must be lowercase words separated by hyphens")
        required = {"action", "os", "script", "interpreter", "description", "effects", "requires", "parameters"}
        if not required <= set(recipe) or set(recipe) - required - {"arguments", "bash_min_version", "requires_venv"}:
            raise ValueError(f"missing or unknown fields in recipe {name}")
        if recipe["action"] not in ACTIONS or recipe["interpreter"] not in INTERPRETERS:
            raise ValueError(f"invalid action/interpreter for {name}")
        if not isinstance(recipe["os"], list) or not recipe["os"] or any(o not in SYSTEMS for o in recipe["os"]):
            raise ValueError(f"invalid OS list for {name}")
        path = local_path(recipe["script"], root)
        package = root.resolve() / "packages" / item["name"]
        workflow = root.resolve() / f"setup_{item['name']}"
        if package not in path.parents and workflow not in path.parents:
            raise ValueError(f"recipe {name} must belong to its package or matching setup directory")
        for field in ("description", "effects"):
            if not isinstance(recipe[field], str) or not recipe[field]:
                raise ValueError(f"{name}: {field} must describe the operation")
        if not isinstance(recipe["requires"], list) or any(
            not isinstance(command, str) or not re.fullmatch(r"[a-zA-Z0-9_.+-]+", command)
            for command in recipe["requires"]
        ):
            raise ValueError(f"{name}: requires must list executable names")
        if not isinstance(recipe["parameters"], dict):
            raise ValueError(f"{name}: parameters must be an object")
        for key, param in recipe["parameters"].items():
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or not isinstance(param, dict):
                raise ValueError(f"{name}: invalid parameter")
            if key in {"REPO_ROOT", "PYTHON", "CLI_PYTHON", "OS"}:
                raise ValueError(f"{name}: parameter {key} is reserved for the runner")
            if set(param) - {"description", "required", "default"} or not isinstance(param.get("description"), str):
                raise ValueError(f"{name}: invalid parameter description")
            if not isinstance(param.get("required", False), bool) or not isinstance(param.get("default", ""), str):
                raise ValueError(f"{name}: invalid parameter default/required flag")
        if "arguments" in recipe:
            args = recipe["arguments"]
            if (not isinstance(args, dict) or not {"minimum", "usage"} <= set(args)
                    or set(args) - {"minimum", "usage", "prefix"}
                    or type(args["minimum"]) is not int or args["minimum"] < 0
                    or not isinstance(args["usage"], str)
                    or not isinstance(args.get("prefix", []), list)
                    or any(not isinstance(value, str) or not value or "\x00" in value
                           for value in args.get("prefix", []))):
                raise ValueError(f"{name}: arguments requires minimum and usage, with an optional string prefix list")
        if not isinstance(recipe.get("requires_venv", False), bool):
            raise ValueError(f"{name}: requires_venv must be a boolean")
        if "bash_min_version" in recipe and (recipe["interpreter"] != "bash" or recipe["bash_min_version"] not in (3, 4, 5)):
            raise ValueError(f"{name}: invalid Bash version")
    for action, targets in defaults.items():
        if action not in {"install", "configure"} or not isinstance(targets, dict):
            raise ValueError("defaults can only select install/configure recipes")
        for target, name in targets.items():
            if name not in recipes or recipes[name]["action"] != action or target not in recipes[name]["os"]:
                raise ValueError(f"invalid {action} default for {target}")


def select(item, action, target, choice=None, optional=False):
    available = {name: r for name, r in item.get("recipes", {}).items()
                 if r["action"] == action and target in r["os"]}
    if choice:
        if choice not in available:
            raise SetupError(f"No {action} recipe '{choice}' for {item['name']} on {target}. "
                             f"Choices: {', '.join(available) or 'none'}")
        return ("script", available[choice], choice)
    # Existing narrow, managed methods always take priority over migrated alternatives.
    if action in {"install", "configure"} and target in item.get(action, {}):
        return ("manager" if action == "install" else "builtin", item[action][target], action)
    default = item.get("defaults", {}).get(action, {}).get(target)
    if default:
        return ("script", available[default], default)
    if available:
        raise SetupError(f"Choose a {action} recipe for {item['name']}: "
                         + ", ".join(available) + ". Use --recipe NAME (or --" + action + "-recipe with setup).")
    if optional:
        return None
    raise SetupError(f"No managed {action} recipe for {item['name']} on {target}. Use ./setup show {item['name']} --os {target}.")


def script_command(recipe, arguments):
    interpreter = recipe["interpreter"]
    if interpreter == "python3":
        prefix = [python_env.executable() if recipe.get("requires_venv") else sys.executable]
    elif interpreter == "bash":
        prefix = ["bash", "-e", "-o", "pipefail"]
    elif interpreter == "sh":
        prefix = ["sh", "-e"]
    else:
        prefix = [interpreter]
    fixed_arguments = recipe.get("arguments", {}).get("prefix", [])
    return [*prefix, str(local_path(recipe["script"])), *fixed_arguments, *arguments]


def working_directory(recipe):
    script = local_path(recipe["script"])
    if (ROOT.resolve() / "packages") in script.parents:
        return script.parent
    # Existing standalone workflows resolve relative inputs from the caller.
    return None


def describe(operation, arguments, parameters, target=None):
    kind, recipe, name = operation
    if (kind == "manager" and recipe["manager"] == "pip") or (kind == "script" and recipe.get("requires_venv")):
        print("  " + python_env.description())
    if kind == "manager":
        for argv in managers.commands(recipe, target):
            print("  " + shlex.join(argv))
        print("  The package manager may install required dependencies.")
    elif kind == "builtin":
        for line in configuration.describe(recipe):
            print("  " + line)
    else:
        print(f"  Recipe: {name}\n  {recipe['effects']}")
        print("  " + shlex.join(script_command(recipe, arguments)))
        print("  Working directory: " + str(working_directory(recipe) or os.getcwd()))
        if recipe.get("arguments"):
            print("  Script arguments: " + recipe["arguments"]["usage"])
        for key, param in recipe["parameters"].items():
            value = parameters.get(key, param.get("default", "<required>" if param.get("required") else "<unset>"))
            print(f"  {key}={value} — {param['description']}")


def preflight(operation, arguments, parameters, check_commands=True):
    """Validate inputs before any writes; probe commands again before execution."""
    kind, recipe, name = operation
    if kind == "manager":
        managers.require(recipe["manager"])
        return
    if kind == "builtin":
        return
    for key, param in recipe["parameters"].items():
        if param.get("required") and not parameters.get(key, param.get("default")):
            raise SetupError(f"Recipe {name} requires --set {key}=VALUE: {param['description']}")
    spec = recipe.get("arguments", {})
    if len(arguments) < spec.get("minimum", 0):
        raise SetupError(f"Recipe {name} requires arguments after --: {spec['usage']}")
    if not check_commands:
        return
    interpreter = script_command(recipe, arguments)[0]
    if recipe.get("requires_venv"):
        managers.require("pip")
        if recipe["interpreter"] == "python3":
            # The managed interpreter may not exist until execution.
            interpreter = sys.executable
    for executable in [interpreter, *recipe["requires"]]:
        if not shutil.which(executable):
            raise SetupError(f"Recipe {name} requires '{executable}'; it will not be installed automatically.")
    if recipe.get("bash_min_version"):
        result = managers.capture(["bash", "-c", 'printf "%s" "${BASH_VERSINFO[0]}"'])
        if result.returncode or not result.stdout.isdigit() or int(result.stdout) < recipe["bash_min_version"]:
            raise SetupError(f"Recipe {name} requires Bash {recipe['bash_min_version']}+ on PATH.")


def execute(operation, arguments, parameters, target):
    kind, recipe, name = operation
    if kind == "manager":
        managers.install(recipe)
    elif kind == "builtin":
        configuration.configure(recipe)
    else:
        if recipe.get("requires_venv"):
            python_env.prepare()
            environment = python_env.environment()
            python = python_env.executable()
        else:
            environment = os.environ.copy()
            python = sys.executable
        # Only declared, namespaced parameters enter the script environment.
        for key, param in recipe["parameters"].items():
            environment.pop("SETUP_" + key, None)
            if key in parameters or "default" in param:
                environment["SETUP_" + key] = parameters.get(key, param.get("default", ""))
        environment.update(SETUP_REPO_ROOT=str(ROOT), SETUP_PYTHON=python,
                           SETUP_CLI_PYTHON=sys.executable, SETUP_OS=target)
        result = subprocess.run(script_command(recipe, arguments), cwd=working_directory(recipe),
                                env=environment, check=False)
        if result.returncode:
            raise SetupError(f"Recipe {name} failed with exit code {result.returncode}; later phases were not run.")
