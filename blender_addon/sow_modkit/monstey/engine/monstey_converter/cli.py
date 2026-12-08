"""Machine-readable CLI shared by the desktop UI and packaged engine."""

from __future__ import annotations
import argparse
import json

import numpy as np
from .gltf import Monstey_Error
from .converter import Monstey_Inspect, Monstey_Preview, Monstey_Convert


class Monstey_Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Monstey_Error("INVALID_ARGUMENT", message)


def Monstey_Arguments(argv=None):
    parser = Monstey_Parser(
        prog="monstey-converter",
        description="GLB2 to native MMSH17 using a user-supplied template.",
    )
    commands = parser.add_subparsers(
        dest="command", required=True, parser_class=Monstey_Parser
    )
    inspect = commands.add_parser("inspect")
    inspect.add_argument("--input", required=True)
    preview = commands.add_parser("preview")
    preview.add_argument("--input", required=True)
    preview.add_argument("--output", required=True)
    preview.add_argument("--container", type=int)
    preview.add_argument("--primitive", type=int)
    preview.add_argument("--scale", type=float)
    for axis in ("x", "y", "z"):
        preview.add_argument("--rotate-" + axis, type=float, default=0.0)
    for name in ("preflight", "convert"):
        p = commands.add_parser(name)
        p.add_argument("--input", required=True)
        p.add_argument("--template", required=True)
        p.add_argument("--output", required=True)
        p.add_argument("--container", type=int, default=0)
        p.add_argument("--primitive", type=int)
        p.add_argument("--scale", type=float, default=100.0)
        p.add_argument("--binding", choices=("rigid", "mapped"), default="rigid")
        p.add_argument("--bone", type=int, default=0)
        p.add_argument("--map")
        p.add_argument("--extract-textures")
        for axis in ("x", "y", "z"):
            p.add_argument("--rotate-" + axis, type=float, default=0.0)
    return parser.parse_args(argv)


def Monstey_Main(argv=None):
    try:
        args = Monstey_Arguments(argv)
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            if args.command == "inspect":
                result = Monstey_Inspect(args.input)
            elif args.command == "preview":
                result = Monstey_Preview(args)
            else:
                result = Monstey_Convert(args)
        envelope = dict(ok=True, result=result, error=None)
        code = 0
    except Monstey_Error as e:
        error = dict(code=e.code, message=str(e))
        if e.details is not None:
            error["details"] = e.details
        envelope = dict(ok=False, result=None, error=error)
        code = 1
    except (FileNotFoundError, PermissionError, FileExistsError, OSError) as e:
        envelope = dict(
            ok=False, result=None, error=dict(code="IO_ERROR", message=str(e))
        )
        code = 1
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OverflowError,
        ArithmeticError,
    ) as e:
        envelope = dict(
            ok=False, result=None, error=dict(code="INVALID_INPUT", message=str(e))
        )
        code = 1
    except KeyboardInterrupt:
        envelope = dict(
            ok=False,
            result=None,
            error=dict(code="CANCELLED", message="Operation cancelled"),
        )
        code = 1
    except Exception as e:
        envelope = dict(
            ok=False, result=None, error=dict(code="INTERNAL_ERROR", message=str(e))
        )
        code = 1
    print(
        json.dumps(envelope, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    )
    return code
