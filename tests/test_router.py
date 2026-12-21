from atlas.router.classifier import classify
from atlas.router.router import TaskRouter
from atlas.rlm.prompts import SYSTEM_PROMPT
from atlas.util import sha256


def test_classifier_shapes():
    assert classify("What termination notice does CON-0042 require?")["kind"] == "lookup"
    assert classify("How many errors did service alpha log?")["kind"] == "aggregation"
    assert classify("List every contract missing a termination clause across the portfolio")["kind"] == "exhaustive"
    assert classify("Compare the indemnity cap in CON-0001 and CON-0002")["kind"] == "multihop"


def test_gate_locks_and_unlocks_rlm(env):
    store = env["store"]
    router = TaskRouter(store, env["config"])
    template = sha256(SYSTEM_PROMPT)[:12]
    locked = router.decide("List every contract missing a termination clause", corpus_docs=14)
    assert locked.route == "rag" and "gate" in locked.reason
    store.save_gate(env["config"].root_model, template, True, 0.9, 0.4, 0.15, {})
    unlocked = router.decide("List every contract missing a termination clause", corpus_docs=14)
    assert unlocked.route == "rlm"
    store.save_gate(env["config"].root_model, template, False, 0.1, 0.4, 0.15, {})
    blocked = router.decide("List every contract missing a termination clause", corpus_docs=14)
    assert blocked.route == "rag"
