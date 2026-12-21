import os
import subprocess
import sys

CODE = ("from atlas.corpus.index import _dense_vec; "
        "print(sum(_dense_vec('alpha beta gamma'))); ")


def test_dense_vector_is_stable_across_hash_seeds():
    outputs = []
    for seed in ("1", "2"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        out = subprocess.run([sys.executable, "-c", CODE], capture_output=True, text=True,
                             env=env, check=True)
        outputs.append(out.stdout.strip())
    assert outputs[0] == outputs[1]
