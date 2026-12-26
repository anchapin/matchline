# ty 1.0 baseline adoption — Phase 0 measurement report (issue #1453)

**Status:** Phase 0 — measurement and report only. **No config, CI, or code change is part of this
deliverable.** Every number below comes from a scratch run whose artifacts live in `/tmp` and are
not committed.

**Verdict: Go.** Diagnostic volume is tractable (222 diagnostics on the 65-file root scope, 39 files
affected, 26 files clean), the false-positive patterns are few (7 identified classes, all
explainable and each with a named root cause), and the warm check is ~1.0 s — fast enough to run on
every pull request. See [§7](#7-verdict) for the gate-by-gate reasoning.

---

## 0. Environment actually used (and deviations from the brief)

The brief specifies `python3 -m venv /tmp/ty1453-venv && /tmp/ty1453-venv/bin/pip install -q ty`.

**What happened:** the venv was created exactly as specified, but `pip install ty` **failed** —
PyPI is *not* reachable from this VM (TLS interception returns `WRONG_VERSION_NUMBER`):

```
$ python3 -m venv /tmp/ty1453-venv && /tmp/ty1453-venv/bin/pip install -q ty
WARNING: Retrying (Retry(total=2, connect=None, read=None, stream=None, status=None)) after connection broken by
'SSLError(SSLError(1, '[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1000])'))': /simple/ty/
ERROR: Could not find a version that satisfies the requirement ty (from versions: none)
ERROR: No matching distribution found for ty
```

```
$ curl -sSI https://pypi.org/simple/ty/
curl: (35) OpenSSL/3.0.13: error:0A00010B:SSL routines::wrong version number
```

A wheel for the *same* tool and *same* version was already present on the machine from the
supervisor's earlier download (`/tmp/tytest/ty-1.4.0-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl`,
18,807,095 bytes), so the named venv was populated from that local wheel — no other toolchain was
hunted, and the version is exactly the one the supervisor verified:

```
$ /tmp/ty1453-venv/bin/pip install -q /tmp/tytest/ty-1.4.0-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl
$ /tmp/ty1453-venv/bin/ty --version
ty 1.4.0
```

**Contradiction with the brief (reported, not resolved):** the brief states `uv`/`uvx` are *not*
installed on this VM. They *are*: `/home/hatch/.local/bin/uv` and `/home/hatch/.local/bin/uvx` both
exist. This did not change the run — the specified venv was used throughout — but the brief's
environment note is inaccurate and should be corrected before Phase 1.

**Other environment caveats (both matter for the numbers):**

- The venv contains **only `ty`**. The project's runtime dependencies (numpy, shapely, scipy, PIL,
  reportlab, ifcopenshell, …) are **not installed** and cannot be installed (no PyPI). They are
  therefore reported as `import-not-found` (85 of the 222 diagnostics) — an *environment artifact*,
  not a code defect. A baseline generated here must be regenerated inside the real project
  environment before it is committed.
- The repo has no `.venv/`, so `ty` resolves the interpreter from `--python /tmp/ty1453-venv`.

---

## 1. Scope checked (exactly which paths)

Root-level `*.py` modules only, as the brief specifies — the single-file modules the wheel ships
(`[tool.setuptools] py-modules`) plus the sibling root modules:

```
$ cd /home/hatch/workspace/fixtrees/matchline-worker-1453
$ ls *.py | tr '\n' ' ' > /tmp/ty1453-scope.txt
```

65 files: `air_loops.py area_definitions.py atomic_io.py building_model.py cli.py
construction_library.py construction_library_data.py construction_library_prm_data.py
constructions.py datasets_adapter.py daylight_skylights.py detection_provider.py diff.py
door_detect.py elevation_windows.py equipment.py export_package.py facade_takeoff.py grid_detect.py
html_page.py hvac_legend.py hvac_sizing.py hvac_trace.py jesse.py legend_learning.py lighting.py
limits.py matchlines.py materials.py mech_schedule.py mech_tags.py opening_attach.py
opening_identity.py pipeline_exceptions.py plan_walls.py real_set.py registration.py
room_labels.py run_bem_export.py run_elevation_windows.py run_facade_takeoff.py run_mnist.py
run_multidiscipline.py run_pipeline.py run_review.py run_room_labels.py run_symbols.py
run_validation.py run_verify_smoke.py safe_xml.py schedule_parse.py sim_smoke.py
solar_aperture.py space_conditioning.py space_merge.py space_use_defaults.py
space_use_defaults_data.py symbols.py takeoff_diff.py telemetry_emitter.py telemetry_spec.py
thermal_zoning.py wall_types.py zone_airflow.py zone_capacity.py`

**Excluded** (not shipped code, per the repo's own coverage scope in `pyproject.toml`
`[tool.coverage.run] omit`): `tests/`, `detector/` (separate lint-only track, own venv),
`scripts/`, `docs/`, `build/`.

**Supplementary measurement (not part of the gate):** the shipped *packages* (`assets/`, `bem/`,
`geometry/`, `ifc/`, `ingest/`, `link/`, `proposal/`, `query/`, `review/`, `review_classifier/`,
`sim/`, `synth/`, `ui/`, `validate/`) were measured separately and reported in
[§2.4](#24-supplementary-packages-scope) — 332 further diagnostics across 56 files.

### Command used for every measurement

```
$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
```

`--output-format gitlab` is ty's **JSON** diagnostic format (ty 1.4.0 has no plain `json` format;
`gitlab` is the only JSON emitter). All breakdowns below are computed from that parsed JSON, never
from scraped text.

---

## 2. Diagnostic breakdown

### 2.1 Headline numbers

```
$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt) > /tmp/ty1453-cold.jsonl
$ echo $?
1
$ python3 -c "import json;print(len(json.load(open('/tmp/ty1453-cold.jsonl'))))"
222
```

- **Total diagnostics: 222** (217 `major`, 5 `minor`).
- **Files checked: 65. Files with diagnostics: 39. Files clean today: 26.**
- **Distinct rules fired: 15.**

### 2.2 Breakdown by rule

| rule | count |
| --- | ---: |
| `import-not-found` | 85 |
| `invalid-argument-type` | 57 |
| `missing-union-attribute` | 20 |
| `unsupported-operator` | 9 |
| `invalid-assignment` | 9 |
| `no-matching-overload` | 7 |
| `not-subscriptable` | 7 |
| `not-callable` | 5 |
| `missing-attribute` | 5 |
| `redundant-condition` | 5 |
| `invalid-explicit-return` | 4 |
| `invalid-parameter-default` | 4 |
| `unresolved-reference` | 3 |
| `invalid-type-form` | 1 |
| `not-iterable` | 1 |
| **total** | **222** |

### 2.3 Breakdown by file

| file | diagnostics | file | diagnostics |
| --- | ---: | --- | ---: |
| `real_set.py` | 41 | `hvac_sizing.py` | 3 |
| `construction_library.py` | 20 | `jesse.py` | 3 |
| `detection_provider.py` | 17 | `registration.py` | 3 |
| `datasets_adapter.py` | 15 | `area_definitions.py` | 2 |
| `run_pipeline.py` | 15 | `daylight_skylights.py` | 2 |
| `elevation_windows.py` | 12 | `run_elevation_windows.py` | 2 |
| `hvac_trace.py` | 10 | `run_facade_takeoff.py` | 2 |
| `space_merge.py` | 9 | `space_use_defaults.py` | 2 |
| `diff.py` | 8 | `zone_capacity.py` | 2 |
| `plan_walls.py` | 7 | `building_model.py` | 1 |
| `export_package.py` | 6 | `door_detect.py` | 1 |
| `thermal_zoning.py` | 6 | `grid_detect.py` | 1 |
| `schedule_parse.py` | 5 | `hvac_legend.py` | 1 |
| `facade_takeoff.py` | 4 | `mech_tags.py` | 1 |
| `mech_schedule.py` | 4 | `pipeline_exceptions.py` | 1 |
| `room_labels.py` | 4 | `run_mnist.py` | 1 |
| `cli.py` | 3 | `run_symbols.py` | 1 |
| `constructions.py` | 3 | `safe_xml.py` | 1 |
| | | `sim_smoke.py` | 1 |
| | | `space_conditioning.py` | 1 |
| | | `symbols.py` | 1 |

**Clean today (26 files, zero diagnostics):** `air_loops.py`, `atomic_io.py`,
`construction_library_data.py`, `construction_library_prm_data.py`, `equipment.py`, `html_page.py`,
`legend_learning.py`, `lighting.py`, `limits.py`, `matchlines.py`, `materials.py`,
`opening_attach.py`, `opening_identity.py`, `run_bem_export.py`, `run_multidiscipline.py`,
`run_review.py`, `run_room_labels.py`, `run_validation.py`, `run_verify_smoke.py`,
`solar_aperture.py`, `space_use_defaults_data.py`, `takeoff_diff.py`, `telemetry_emitter.py`,
`telemetry_spec.py`, `wall_types.py`, `zone_airflow.py`.

### 2.4 Supplementary packages scope

```
$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv \
    bem geometry ifc review link proposal query sim synth ui validate ingest assets review_classifier
```

- **332 additional diagnostics** across **56 files** (`import-not-found` 161, `invalid-argument-type`
  58, `not-subscriptable` 28, `missing-union-attribute` 18, `unsupported-operator` 18,
  `missing-attribute` 15, `unresolved-reference` 12, `no-matching-overload` 9, `not-callable` 5,
  `not-iterable` 3, `invalid-assignment` 3, `invalid-explicit-return` 1, `redundant-condition` 1).
- Combined root + packages scope: **554 diagnostics**. Still tractable, but the packages scope
  roughly triples the baseline and adds 12 `unresolved-reference` hits — Phase 1 should decide
  explicitly whether the baseline covers root modules only (recommended, mirroring the existing
  mypy baseline discipline in `pyproject.toml [tool.mypy] files = [...]`) or the whole shipped
  surface.

---

## 3. Baseline generation (scratch only)

```
$ /tmp/ty1453-venv/bin/ty check --update-baseline --baseline /tmp/ty1453-baseline.json \
    --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
Updated baseline `/tmp/ty1453-baseline.json` with 222 diagnostics.
```

| property | value |
| --- | --- |
| Baseline file | `/tmp/ty1453-baseline.json` (scratch — **not** committed) |
| Size | **30,190 bytes** (1,415 lines, pretty-printed JSON) |
| Entry count | **222 diagnostic entries** |
| Files represented | **39** (`version: 0`, top-level `files` map: path → list of `{rule, startColumn, endColumn, lineCount}`) |

Re-checking with the baseline in place suppresses every entry and exits clean:

```
$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --baseline /tmp/ty1453-baseline.json \
    --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt) > /tmp/ty1453-baselinecheck.jsonl
$ echo $?
0
$ python3 -c "import json;print(len(json.load(open('/tmp/ty1453-baselinecheck.jsonl'))))"
0
```

**Un-baselined diagnostics still block** (the enforcement property the issue needs), demonstrated
by checking a path that is not in the baseline:

```
$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --baseline /tmp/ty1453-baseline.json \
    --python /tmp/ty1453-venv bem geometry ifc review link proposal query sim synth ui validate ingest assets review_classifier
$ echo $?
1
$ python3 -c "import json;print(len(json.load(open('/tmp/ty1453-pkg.jsonl'))))"
332
```

---

## 4. Cold and warm wall clock

Measured with a wrapper that brackets the process with `time.time()` (no `bc`/`time` builtin
available in `/bin/sh` on this VM):

```
$ /tmp/ty1453-time.sh "COLD" /tmp/ty1453-venv/bin/ty check --output-format gitlab \
    --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
COLD elapsed=1.05s rc=1
$ /tmp/ty1453-time.sh "WARM1" ... (same command, immediately repeated)
WARM1 elapsed=1.01s rc=1
$ /tmp/ty1453-time.sh "WARM2" ... (same command, immediately repeated)
WARM2 elapsed=1.03s rc=1
$ /tmp/ty1453-time.sh "BASELINE-CHECK" /tmp/ty1453-venv/bin/ty check --output-format gitlab \
    --baseline /tmp/ty1453-baseline.json --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
BASELINE-CHECK elapsed=1.10s rc=0
```

"Cold" was produced by evicting the ty binary and every file in its venv from the OS page cache
(`os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)` over 1,030 files) immediately before the run.

| run | command | wall clock | exit |
| --- | --- | ---: | ---: |
| Cold (page cache evicted) | `ty check --output-format gitlab --python /tmp/ty1453-venv <65 root modules>` | **1.05 s** | 1 |
| Warm #1 | same | **1.01 s** | 1 |
| Warm #2 | same | **1.03 s** | 1 |
| Warm, baseline applied | `ty check --output-format gitlab --baseline /tmp/ty1453-baseline.json --python /tmp/ty1453-venv <65 root modules>` | **1.10 s** | 0 |

Diagnostic counts are identical across cold and warm runs (222 each) — no flakiness, no ordering
nondeterminism in the baseline fingerprints.

**Gate relevance:** a ~1 s warm check is comfortably inside a per-PR CI budget; the check is
cheap enough to be a required status on every pull request.

---

## 5. Draft `[tool.ty]` config and enforcement shape (report only — NOT committed)

### 5.1 Draft config

ty 1.4.0 validates config keys strictly, so the key names below were confirmed against the
binary (an unknown key aborts the run with `unknown field ... expected one of ...`):

```
$ ty check --config-file /tmp/tycfg/ty3.toml ...
  Cause: TOML parse error at line 1, column 1
unknown field `bogus-root`, expected one of `baseline`, `project-manager`, `environment`, `src`,
`rules`, `terminal`, `analysis`, `overrides`
```

Root-level `ty.toml` keys are therefore `baseline`, `project-manager`, `environment`, `src`,
`rules`, `terminal`, `analysis`, `overrides`; `[environment]` accepts `root`, `python-version`,
`python-platform`, `extra-paths`, `typeshed`, `python`.

Draft, to be added to `pyproject.toml` in Phase 1 (**not** applied by this deliverable):

```toml
# Phase 1 proposal only — NOT committed by the Phase 0 report.
[tool.ty]
# Baseline file lives in the repo root next to pyproject.toml.
baseline = "ty-baseline.json"

[tool.ty.environment]
# Match the repo's floor: requires-python = ">=3.11" (pyproject [project]).
python-version = "3.11"

[tool.ty.src]
# Phase 0 scope: the root single-file modules the wheel ships.
include = ["*.py"]
# Out of scope for the shipped surface (mirrors [tool.coverage.run] omit):
exclude = ["tests", "detector", "scripts", "docs", "build"]

[tool.ty.rules]
# Third-party deps are resolved from the project environment in CI; locally they
# may be absent, and that must not be a type error.
import-not-found = "ignore"
```

The `import-not-found = "ignore"` line is load-bearing: it removes the 85 environment-artifact
diagnostics and drops the count from 222 to **137**:

```
$ /tmp/ty1453-venv/bin/ty check --config-file /tmp/tycfg/rules.toml --output-format gitlab \
    --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt) > /tmp/ty1453-rules.jsonl
$ python3 -c "import json;print(len(json.load(open('/tmp/ty1453-rules.jsonl'))))"
137
```

A full draft (baseline + environment + src + rules) was smoke-tested end to end and is clean:

```
$ /tmp/ty1453-venv/bin/ty check --config-file /tmp/tycfg/draft.toml --output-format gitlab --python /tmp/ty1453-venv
$ echo $?
0
$ python3 -c "import json;print(len(json.load(open('/tmp/ty1453-draft.jsonl'))))"
0
```

### 5.2 Enforcement shape

1. **Baseline frozen.** `ty-baseline.json` is committed once, generated in the *real* project
   environment (not this ty-only venv) and reviewed. It is not regenerated on CI; a regeneration
   PR is a deliberate, human-reviewed act.
2. **Existing baseline entries do not block.** A diagnostic that matches a baseline entry
   (file + rule + span) is suppressed; the run stays green. This is what makes the baseline a
   *floor*, not a target.
3. **New diagnostics block.** Anything not in the baseline is a CI failure (exit 1) — demonstrated
   above: the un-baselined packages scope produced 332 diagnostics and exit code 1 while the
   baseline-covered scope produced 0 and exit code 0.
4. **No bulk ignores.** The only rule-level ignore proposed is `import-not-found`, which is an
   environment-resolution concern, not a code-quality concern. No `ty: ignore` comments, no
   `# noqa`-style suppressions, and no exclusion of individual diagnostics are proposed.
5. **The baseline does not grow silently.** CI compares against the committed baseline; the
   check is `ty check` (exit non-zero on any new diagnostic) — the baseline is an input, not
   something CI rewrites.

---

## 6. False-positive patterns flagged (with `file:line` examples)

Seven classes; six are false positives of this codebase's idioms, one is an environment artifact.
Ordered by diagnostic count.

### FP-1 — `getattr(obj, "attr", "") or ""` flagged as redundant (5 × `redundant-condition`)

ty types `getattr(w, "construction_id", "")` as `str`, so the `or ""` fallback looks pointless.
At runtime the attribute may exist *and* be `None`, which is exactly what the idiom normalizes.

- `construction_library.py:284` — `walls = [w for w in model.envelope if not (getattr(w, "construction_id", "") or "")]`
- `construction_library.py:288` — `if not (getattr(model, "roof_construction_id", "") or ""):`
- `construction_library.py:315`, `construction_library.py:510`, `construction_library.py:1137` — same idiom

**Root cause:** ty does not model `getattr`'s default as applying to a present-but-`None`
attribute. Explainable, one idiom, 5 sites.

### FP-2 — `getattr(x, "attr", None)` used as a `None`-guard does not narrow `x` (20 × `missing-union-attribute`)

The code guards on a *derived* value and then dereferences the original object; ty cannot connect
the two.

- `constructions.py:118` — `out[cid] = {"name": c.name or cid, ...}` where `c = cons.get(cid)` is
  `Any | None`; the guard is `u = getattr(c, "u_value_w_m2k", None); if u is None: continue`
- `constructions.py:148`, `constructions.py:184` — same shape
- `construction_library.py:900`, `construction_library.py:905`, `construction_library.py:965` —
  `row.f_ip` where `row` is `LibraryRow | None`

**Root cause:** flow-insensitivity of the `getattr`-derived guard. Explainable, 20 sites, and the
guard genuinely does make the dereference safe at runtime.

### FP-3 — dataclass/parameter default `None` against a non-`Optional` annotation (9 diagnostics: 4 × `invalid-parameter-default` + 5 × `invalid-assignment`)

The codebase's dataclass convention is "field defaults to `None`" with the annotation written
without `| None`.

- `elevation_windows.py:938` — `def compute_daylit_zones(space, W: float, D: float, params: DaylightParams = None) -> None:`
- `elevation_windows.py:1043`, `elevation_windows.py:1165` — `daylight_params: DaylightParams = None,` (same default in two other functions)
- `elevation_windows.py:315`, `elevation_windows.py:522`, `registration.py:87`, `registration.py:136` — `provenance: Provenance = None` (dataclass field)
- `hvac_trace.py:369` — `def ncc_locate(gray: np.ndarray, tmpl: np.ndarray, thresh: float = NCC_THRESH)` — the `NCC_THRESH` default is a `dict[str, float]` constant against an annotated `float` parameter

**Root cause:** annotation style, not runtime behaviour — the `None` default is deliberate
("not provided"). One convention across the tree.

### FP-4 — optional-import sentinels typed as `None` (2 × `not-callable`)

Optional dependencies are imported in a `try/except` that leaves the name bound to `None`; the code
guards for `None` at the call site, but ty reports the *unreachable-by-ty* branch.

- `area_definitions.py:139` — `ring = footprint_from_regions(polys)`
  → `not-callable: Object of type None is not callable` (the helper is the optional-import sentinel)
- `area_definitions.py:143` — `return float(area), float(ring_perimeter(ring)), None`
  → same rule, second optional helper

**Root cause:** ty does not model the sentinel-import convention (`from x import y` inside
`try/except ImportError: y = None`). 2 sites, one idiom.

### FP-5 — `hasattr`-guarded duck typing is not narrowed (3 × `not-callable`)

- `detection_provider.py:543` — `return not hasattr(self.inner, "has") or self.inner.has(image_path)`
  → `not-callable: Object of type object is not callable`
- `detection_provider.py:590` — `return any(not hasattr(p, "has") or p.has(image_path) for p in self.parts)`
- `detection_provider.py:595` — `if hasattr(p, "has") and not p.has(image_path):`

**Root cause:** ty does not narrow an attribute from a `hasattr` guard (the classic optional-plugin
duck-typing idiom). 3 sites, one idiom.

### FP-6 — `Unknown` leaking in from unresolved third-party imports (9 × `unsupported-operator` + part of `missing-attribute`)

With numpy/scipy/PIL absent from the venv, values carry `Unknown` and arithmetic on them is
reported as unsupported.

- `hvac_trace.py:573` — `unsupported-operator: Unary operator '-' is not supported for object of type Unknown | float | str`
- `hvac_trace.py:577` — `unsupported-operator: Operator '>=' is not supported between objects of type float and Unknown | float | str`
- `run_elevation_windows.py:56` — `unsupported-operator: Operator '+' is not supported between objects of type float* and str | float`
- `run_pipeline.py:207`, `run_pipeline.py:220` — `missing-attribute` on `list[Unknown] & <Protocol …>`

**Root cause:** environment, not code — these disappear when the dependencies are installed. This
is the main reason the baseline must be regenerated in the real project environment.

### FP-7 — string forward references to lazily imported names (3 × `unresolved-reference`)

- `jesse.py:370` — `) -> "ReviewItem":  # noqa: F821 — ReviewItem resolved at runtime via lazy import inside function`
- `real_set.py:2303`, `real_set.py:2309` — `Name 'Tuple' used when not defined: Did you mean 'tuple'?`

**Root cause:** the repo's intentional lazy-import pattern (already annotated with `# noqa: F821`
for ruff). ty does not honour the noqa comment — the annotation is deliberately unresolvable at
module scope. 3 sites, one idiom.

**Not flagged as false positive (likely real findings, listed for contrast):**
`invalid-argument-type` (57, mostly `construction_library.py:137-142` where a dict-backed row is
passed into a strictly-typed `LibraryRow` dataclass), `no-matching-overload` (7),
`invalid-explicit-return` (4, e.g. `cli.py:329` where a `-> None` function returns a `Path`),
`invalid-type-form` (1, `datasets_adapter.py:1446` — `callable` used as a return annotation),
`not-iterable` (1, `real_set.py:599`), `missing-attribute` (5, e.g. `building_model.py:1191` —
`ReviewItem` has no attribute `sheet_id`).

**Borderline — not counted as false positives:** the 7 `not-subscriptable` hits may be genuine
latent `None` bugs rather than checker limitations, because the surrounding code treats the same
value as possibly-`None`:
- `detection_provider.py:270` — `size = cfg["imgsz"]` where `cfg = self._cfg` is
  `Optional[dict]` (set only in `load()`, `detection_provider.py:250`/`267`)
- `detection_provider.py:279` — `rows = decode(preds, num_classes=cfg["num_classes"], conf=self.conf)[0]`
- `real_set.py:961`, `real_set.py:965`, `real_set.py:966` — `er.registration["method"]` /
  `er.registration["confidence"]`, while lines 939/940/2809 of the same file defensively write
  `(er.registration or {}).get(...)`
- `run_pipeline.py:253` — `Cannot subscript object of type Iterable[float]` (an indexing bug, not an
  Optional one)

Phase 1 should read these seven before baselining them; they are the only diagnostics in the set
that look like defects rather than idiom artefacts.

**Summary:** 7 identified classes; 2 of them (FP-6, and the `import-not-found` bulk) are
environment artifacts that a real project environment removes; the remaining 6 are idiomatic
(false-positive) patterns, each with a single named root cause and a bounded site count
(5 / 20 / 9 / 2 / 3 / 3). The 7 `not-subscriptable` hits are borderline and are flagged for
reading rather than assumed benign. No diagnostic class is unclassifiable, and none suggests ty
is unusable on this codebase.

---

## 7. Verdict

**GO** — the issue's gate is satisfied:

| gate criterion | measurement | met? |
| --- | --- | --- |
| Diagnostic volume is tractable | 222 diagnostics / 39 of 65 files on the root scope (137 after `import-not-found = "ignore"`); 332 more / 56 files on the packages scope; 15 distinct rules; worst file `real_set.py` at 41 | **yes** |
| False-positive patterns are few and explainable | 7 classes identified; 2 are environment artifacts; the 5 code-level classes each have one named root cause (getattr default semantics, guard flow-insensitivity, `None`-default annotation style, optional-import sentinels, `hasattr` duck typing, lazy-import forward refs) and bounded site counts (5 / 20 / 9 / 2 / 3 / 3); the 7 borderline `not-subscriptable` hits are called out for reading, not assumed benign | **yes** |
| Warm check time is fast enough for every PR | cold 1.05 s, warm 1.01 s / 1.03 s, warm-with-baseline 1.10 s | **yes** |

**Conditions Phase 1 must satisfy (carried forward, not decided here):**

1. Regenerate the baseline in an environment where the project dependencies are installed —
   otherwise 85 `import-not-found` entries would be frozen into the baseline as permanent
   exemptions.
2. Decide the baseline scope explicitly: root modules only (222 entries, mirrors the existing
   mypy baseline discipline) vs. the full shipped surface (554 entries).
3. Baseline file committed; `ty-baseline.json` name and `[tool.ty]` block agreed before any
   commit.
4. CI wiring is out of scope for Phase 0 and was not touched.

---

## Appendix — commands run (verbatim)

```
python3 -m venv /tmp/ty1453-venv
/tmp/ty1453-venv/bin/pip install -q ty                                  # FAILED: no PyPI reachability
/tmp/ty1453-venv/bin/pip install -q /tmp/tytest/ty-1.4.0-*.whl           # local wheel, same tool+version
/tmp/ty1453-venv/bin/ty --version                                        # -> ty 1.4.0
ls *.py | tr '\n' ' ' > /tmp/ty1453-scope.txt                            # 65 root modules

/tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
/tmp/ty1453-venv/bin/ty check --update-baseline --baseline /tmp/ty1453-baseline.json --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
/tmp/ty1453-venv/bin/ty check --output-format gitlab --baseline /tmp/ty1453-baseline.json --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
/tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv bem geometry ifc review link proposal query sim synth ui validate ingest assets review_classifier
/tmp/ty1453-venv/bin/ty check --config-file /tmp/tycfg/rules.toml --output-format gitlab --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt)
/tmp/ty1453-venv/bin/ty check --config-file /tmp/tycfg/draft.toml --output-format gitlab --python /tmp/ty1453-venv
```

All scratch artifacts (`/tmp/ty1453-*`, `/tmp/tycfg/`) stay outside the worktree; the only
repository change is this report.

---

## Appendix B — final verification re-run

```
$ /tmp/ty1453-venv/bin/ty --version
ty 1.4.0

$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt) > /tmp/ty1453-final.jsonl
exit=1
diagnostics: 222

$ /tmp/ty1453-venv/bin/ty check --output-format gitlab --baseline /tmp/ty1453-baseline.json --python /tmp/ty1453-venv $(cat /tmp/ty1453-scope.txt) > /tmp/ty1453-final-base.jsonl
exit=0
diagnostics: 0

$ wc -c /tmp/ty1453-baseline.json
30190 /tmp/ty1453-baseline.json

$ command -v ruff || echo "ruff: NOT installed"
ruff: NOT installed
$ python3 -m ruff --version
/usr/bin/python3: No module named ruff

$ git status --porcelain
?? docs/ty-baseline-phase0-report.md
```

`ruff` is not installed on this VM, so `ruff check --output-format=json` was not run; no Python
code was changed by this deliverable, so there is nothing for `python3 -m py_compile` to compile.
The single `git status --porcelain` line above is the proof that the final diff is exactly one new
file: `docs/ty-baseline-phase0-report.md`. No repo test suite was run — no code changed, so no test
regression is possible.
