"""
Generate MicroController/LeftArm/Strikers/src/tune.h from tuning/tune.py values.

Usage:
  - python -m tuning.gen_tune_h
  - python -m tuning.tune

This keeps Arduino firmware constants in sync with the Python config without
needing runtime JSON or filesystems on the board.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Iterable

_TUNING_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TUNING_DIR.parent
DEFAULT_TUNE_PY = _TUNING_DIR / "tune.py"
DEFAULT_HEADER_OUT = (
    _REPO_ROOT / "MicroController" / "LeftArm" / "Strikers" / "src" / "tune.h"
)


def _load_module_from_path(path: Path):
    spec = importlib.util.spec_from_file_location("_tune_module", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load module from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    return mod


def _fmt_scalar(val: Any, ctype: str) -> str:
    if ctype == "float":
        return f"{float(val)}f"
    elif ctype in {"int", "uint32_t"}:
        return str(int(val))
    else:
        return str(val)


def _fmt_array(vals: Iterable[Any], ctype: str) -> str:
    parts = (
        _fmt_array(v, ctype) if isinstance(v, (list, tuple)) else _fmt_scalar(v, ctype)
        for v in vals
    )
    return "{" + ", ".join(parts) + "}"


def _array_dims(val: Any) -> str:
    dims = ""
    while isinstance(val, (list, tuple)):
        dims += f"[{len(val)}]"
        val = val[0]
    return dims


def render_tune_h(tune_py_path: Path | str = DEFAULT_TUNE_PY) -> str:
    """Return the C header text for the tune.py variables."""
    mod = _load_module_from_path(Path(tune_py_path))

    # Map header names -> (python var name, c type, is_array)
    mapping = {
        "start_state_PICK": ("START_STATE_PICK", "float", True),
        "start_state_PICK_DOWN": ("START_STATE_PICK_DOWN", "float", True),
        "pick_homing_enabled": ("PICK_HOMING_ENABLED", "int", True),
        "pick_homing_max_deviation_mm": ("PICKER_HOMING_MAX_DEVIATION_MM", "float", False),
        "motor_id_PICK": ("MOTOR_ID_PICK", "int", True),
        "home_offset_SLIDE": ("HOME_OFFSET_SLIDE", "int", False),
        "home_offset_PRESS": ("HOME_OFFSET_PRESS", "int", False),
        "home_offset_PICK": ("HOME_OFFSET_PICK", "int", False),
        "current_control_SLIDE": ("CURRENT_CONTROL_SLIDE", "uint32_t", True),
        "current_control_PICK": ("CURRENT_CONTROL_PICK", "uint32_t", True),
        "current_control_PRESS": ("CURRENT_CONTROL_PRESS", "uint32_t", True),
        "pos_control_SLIDE": ("POS_CONTROL_SLIDE", "uint32_t", True),
        "pos_control_PICK": ("POS_CONTROL_PICK", "uint32_t", True),
        "pos_control_PRESS": ("POS_CONTROL_PRESS", "uint32_t", True),
        "mm_to_enc_conversion_factor": ("MM_TO_ENC_CONVERSION_FACTOR", "float", False),
        "presser_cal_frets": ("PRESSER_CAL_FRETS", "int", True),
        "presser_cal_torque": ("PRESSER_CAL_TORQUE", "int", False),
        "presser_cal_slider_ticks": ("PRESSER_CAL_SLIDER_TICKS", "int", True),
    }

    lines: list[str] = []
    lines.append("#ifndef TUNE_H")
    lines.append("#define TUNE_H")
    lines.append("")
    lines.append("// Auto-generated from tuning/tune.py — DO NOT EDIT BY HAND")
    lines.append("// Run: python -m tuning.gen_tune_h  (or python -m tuning.tune)")
    lines.append("")

    for header_name, (py_name, ctype, is_array) in mapping.items():
        if not hasattr(mod, py_name):
            lines.append(f"// Missing in tune.py: {py_name} -> {header_name}")
            continue
        val = getattr(mod, py_name)
        if is_array:
            lines.append(f"const {ctype} {header_name}{_array_dims(val)} = {_fmt_array(val, ctype)};")
        else:
            lines.append(f"const {ctype} {header_name} = {_fmt_scalar(val, ctype)};")

    lines.append("")
    lines.append("#endif // TUNE_H")
    return "\n".join(lines) + "\n"


def generate_tune_h(
    tune_py_path: Path | str = DEFAULT_TUNE_PY,
    header_out_path: Path | str = DEFAULT_HEADER_OUT,
) -> Path:
    """Generate the C header from tune.py variables and write it to disk.

    Returns the output path.
    """
    header_out_path = Path(header_out_path)
    header_out_path.parent.mkdir(parents=True, exist_ok=True)
    header_out_path.write_text(render_tune_h(tune_py_path))
    return header_out_path


def tune_h_is_current(
    tune_py_path: Path | str = DEFAULT_TUNE_PY,
    header_path: Path | str = DEFAULT_HEADER_OUT,
) -> bool:
    """True when the header on disk matches what tune.py would generate now."""
    header_path = Path(header_path)
    return header_path.exists() and header_path.read_text() == render_tune_h(tune_py_path)


if __name__ == "__main__":
    out = generate_tune_h()
    print(f"Generated: {out}")
