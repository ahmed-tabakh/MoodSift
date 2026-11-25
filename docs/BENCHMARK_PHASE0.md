# Phase 0 Benchmark

## Purpose

Phase 0 is an empirical go/no-go gate. It must run on target hardware with real images and human-annotated queries before Phase 3 begins.

## Required Inputs

- `benchmark/images/` with 150 to 300 real images.
- `benchmark/queries.json` with 35 annotated queries.
- Target hardware documented in this file.

## Query Format

```json
{
  "queries": [
    {
      "id": "q01",
      "text": "night neon street",
      "category": "scene",
      "relevant_sha256": ["0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"],
      "filters": {
        "brightness": "dark",
        "temperature": "cool"
      }
    }
  ]
}
```

Categories must include scene, object, color, and metadata queries.

`benchmark/queries.example.json` documents the shape and is not a substitute for the 35 annotated queries. Real images and annotated queries stay out of git.

## Running the Harness

```bash
.venv/bin/python scripts/benchmark_phase0.py \
  --images benchmark/images \
  --queries benchmark/queries.json \
  --output benchmark/results.json \
  --device "target hardware description"
```

`--skip-mirage` and `--skip-clip` record unavailable pipelines without failing the run. `--max-images` and `--synthetic-rows` keep smoke runs short. The harness exits with `1` when the gate fails.

## Pipelines

1. Filename and EXIF baseline
2. Mirage tags plus SQLite FTS5
3. CLIP image-text embeddings only
4. Hybrid Mirage, FTS5, CLIP, and ColorProfile

## Metrics

- Success@10
- Mean reciprocal rank
- Tag precision
- Tag recall
- Tag coverage
- Fallback rate
- p95 indexing latency
- p95 search latency
- Peak RAM
- Database size
- Malformed JSON rate

## Go/No-Go Thresholds

- Success@10 >= 0.70
- MRR >= 0.50
- p95 search <= 300ms
- p95 indexing <= 3.0s per image
- Malformed JSON crash rate == 0%

Search latency must also be measured on a synthetic 10k-row corpus. Document that the corpus is synthetic.

## Fallback

If the gate fails, MoodSift v1 ships English FTS5 plus deterministic color filters. CLIP and Mirage are disabled by default. Record the decision here before changing scope.

## Model Provisioning

Models are downloaded on first run into the application data directory. After provisioning, the app must run with `HF_HUB_OFFLINE=1` and no outbound network access. Record model sizes and cold-start times.
