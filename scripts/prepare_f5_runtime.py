"""Keep training dependencies out of the local F5 inference import path."""
from pathlib import Path


def prepare_f5_runtime() -> bool:
    path = Path(__file__).resolve().parent.parent / ".venv_indicf5/lib/python3.12/site-packages/f5_tts/model/__init__.py"
    if not path.is_file():
        return False
    source = path.read_text()
    eager = "from f5_tts.model.trainer import Trainer"
    changed = False
    if eager in source.split("def __getattr__", 1)[0]:
        source = source.replace(eager, "# Trainer is loaded only when explicitly requested.", 1)
        source += '\n\ndef __getattr__(name):\n    if name == "Trainer":\n        from f5_tts.model.trainer import Trainer\n        return Trainer\n    raise AttributeError(name)\n'
        path.write_text(source)
        changed = True
    utils = path.parent.parent / "infer/utils_infer.py"
    source = utils.read_text()
    if "\nfrom transformers import pipeline\n" in source:
        source = source.replace("\nfrom transformers import pipeline\n", "\n")
        source = source.replace("    asr_pipe = pipeline(", "    from transformers import pipeline\n    asr_pipe = pipeline(")
        utils.write_text(source)
        changed = True
    return changed
