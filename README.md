# tokenscope

Measure a model served over an OpenAI-compatible endpoint, then decide whether to
trust it for a specific job.

    tokenscope --base-url http://127.0.0.1:11434/v1 --model qwen2.5-coder:3b

> The profile README says I build the instruments. This is the instrument for the
> thing I run most: a local model.

Work in progress - this README grows a section per commit, and the commit history
is the walkthrough.

    python -m unittest discover -s tests -v
