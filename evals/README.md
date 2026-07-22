# A/B evaluation harness

The harness freezes tasks, inputs, model labels, and runtime settings before any
outputs are generated. It never calls a model. Run each matrix case in the
appropriate old or new workspace, place the response at the recorded output
path, then validate the complete paired bundle with `econos eval --bundle`.

Human scoring should be blind to workflow. Structural checks complement, but do
not replace, judgments about identification, factual accuracy, independent
reasoning, prose quality, latency, and context usage.
