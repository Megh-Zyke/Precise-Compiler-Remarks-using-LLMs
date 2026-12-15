# Local Qwen model

The local backend uses Qwen2.5-Coder 7B Instruct through Ollama. The default
`qwen2.5-coder:7b` build is Q4_K_M (approximately 4.7 GB).
It matches the model family and parameter size used by *AI Coding Agents Need
Better Compiler Remarks*. The paper does not specify that quantization, so this
is not an exact reproduction of its inference configuration. Record the local
configuration when reporting results.

The completed B0 report uses Q4_K_M weights and an 8192-token context.
Set `OLLAMA_NUM_CTX=8192` to match the [B0 settings](b0.md).

## Start and use

Start Ollama with `ollama serve` if the service is not already running.
In a separate terminal, download the model and preview the B0 prompt from
the project root.

```sh
ollama pull qwen2.5-coder:7b
python -m src.llm_without_remarks --dry-run --kernels s212 --trials 1
```

The preview sends no model requests and writes no results. See the
[B0 runner](b0.md) for experiment commands.

In Python, select this wrapper instead of the Anthropic wrapper:

```python
from src.llm_local import call_llm, extract_code
from src import config

template = (config.ROOT / "prompts" / "agent.txt").read_text(encoding="utf-8")
prompt = template.format(LOOP_SOURCE=source, FEEDBACK=feedback)
result = call_llm(prompt, tag="s114_B0_trial1")
```

`call_llm(prompt, temperature=None, tag="call", *, seed=None, save_response=False, raw_dir=None)`
returns `text`, `code`, `input_tokens`, and `output_tokens`, plus the model digest,
completion reason, and optional raw-response path. It has no imports from the
remote-model wrapper. Generated code and quality can differ between models. It sends the supplied
prompt unchanged, so `prompts/remark_writer.txt` works too. It uses the existing
temperature and output token limit from `src/config.py`. No Anthropic SDK or
API key is needed for this backend. The original wrapper remains available.

Responses stay in memory by default. B0 saves trial counts, rates and the
fastest correct rewrite per eligible kernel in one report. The default
filename is `results/trials_b0_100_seed583.txt`. For debugging only,
`save_response=True` writes a raw JSON response to the ignored `results/raw/`
directory or a specified `raw_dir`.

## Configuration

Optional environment settings for the Python wrapper:

- `OLLAMA_MODEL`: defaults to `qwen2.5-coder:7b`.
- `OLLAMA_HOST`: defaults to `http://127.0.0.1:11434`.
- `OLLAMA_NUM_CTX`: defaults to `4096` tokens.
- `OLLAMA_TIMEOUT`: defaults to `600` seconds per HTTP request.

These are process environment variables; this project does not automatically
load a `.env` file.

Sources: [model distribution](https://ollama.com/library/qwen2.5-coder:7b),
[Windows runtime](https://docs.ollama.com/windows), and
[chat API](https://docs.ollama.com/api/chat).
