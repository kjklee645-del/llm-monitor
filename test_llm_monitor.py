"""Run: python3 test_llm_monitor.py"""
from llm_monitor import merge_llms, parse_llm, token_total

VLLM = "env/bin/python -m vllm.entrypoints.cli.main serve ./model --served-model-name big:120b --nnodes 2 --node-rank {} --master-addr 10.0.0.2 --master-port=29612"
head, worker = parse_llm(VLLM.format(0).split()), parse_llm(VLLM.format(1).split())
assert (head["name"], head["nodes"], head["group"]) == ("big:120b", 2, "10.0.0.2:29612")
assert worker["rank"] == 1
assert head["url"] == "http://localhost:8000" and worker["url"] is None
assert parse_llm("vllm serve m --host 0.0.0.0 --port 81".split())["url"] == "http://localhost:81"
assert token_total('vllm:generation_tokens_total{engine="0"} 5.0\nvllm:generation_tokens_total{engine="1"} 7.0\n'
                   'vllm:generation_tokens_created{engine="0"} 1.7e+09') == 12
assert token_total("") is None

single = parse_llm("python /x/bin/vllm serve org/model --port 1".split())
assert (single["name"], single["nodes"], single["group"]) == ("org/model", 1, None)
assert parse_llm(["bash", "-c", "vllm serve x"]) is None
assert parse_llm(["pip", "install", "vllm"]) is None
assert parse_llm([]) is None

for d in (head, worker, single):
    d["gpu_gb"] = 5
both = merge_llms([("a", [head]), ("b", [worker])])
assert len(both) == 1 and [p["host"] for p in both[0]["parts"]] == ["a", "b"]
assert len(merge_llms([("a", [head])])[0]["parts"]) == 1  # worker node missing
assert len(merge_llms([("a", [single]), ("b", [single])])) == 2  # independent servers stay separate
print("ok")
