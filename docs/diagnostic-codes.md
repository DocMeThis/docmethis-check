# Check Diagnostic Codes

DocMeThis Check emits native `DMT-*` diagnostic codes. The tables list the codes
currently emitted by Check, excluding reserved codes and codes emitted only by
other DocMeThis components.

The [Taxonomy of Documentation Violations (TDV)](https://github.com/DocMeThis/tdv-registry)
provides the cross-tool semantic taxonomy. TDV is referenced here for context;
the tables below contain Check codes only.

## How To Read This Page

A profile sets the severity of an eligible diagnostic. It does not select the
symbols that Check examines. A code is emitted only when all applicable gates
allow it:

1. Its effective severity after the profile and per-code overrides is not
   `disabled`.
2. The symbol type is included by `symbol-kinds`.
3. The symbol's effective visibility is included by `include-visibility`.
4. Additional gates, such as `property-accessors`, `dia`, path filters, or a
   diagnostic-specific option, allow the check.

## Default Symbol Selection

Unless overridden, Check uses this configuration:

```toml
profile = "standard"
dia = true
include-visibility = ["public"]
symbol-kinds = ["function", "method", "class"]
property-accessors = ["getter", "setter"]
```

Use `property-accessors = []` (or `--property-accessors ""`) to skip direct and
DIA checks for getters and setters while keeping ordinary methods selected by
`symbol-kinds`.

Bold cells show the resulting default-eligible combination after all gates:
selected kinds, `public` effective visibility, and Standard severity. A bold
code is eligible by default, not guaranteed to produce a finding. Rows that
require a non-default option remain unbolded. Add modules,
protected/private visibility, or non-default diagnostic options explicitly
when needed.

In the tables, the `Symbol kinds` column uses the exact values accepted by
`symbol-kinds`. Comma-separated kinds are alternatives; `class + method` for
`DMT-4301` means that both selections are required. The `Visibility` column
uses the exact values accepted by `include-visibility`. `N/A` means that the
setting does not apply.

These are the built-in Check profiles:

- **Loose** reports only contract changes likely to mislead readers. It does
  not report missing docstrings or presentation findings.
- **Standard** covers normal documentation and contract quality. Presentation
  findings remain warnings.
- DIA findings remain warnings under Standard; Strict promotes them to errors.
- **Strict** enables every current Check rule and promotes more contract and
  behavior gaps to errors; presentation findings remain warnings. The symbol
  selection gates above still apply.
- The profile levels are monotonic: a stricter profile only enables a
  diagnostic or raises its level from `disabled` to `warning` to `error`.
- `disabled` means that the profile does not emit the diagnostic unless an
  explicit per-code override enables it.
- **Fixable** describes current automatic-patch support in
  [DocMeThis Fix](https://docmethis.com/en/ci-fix/start): `✓` means the row is
  supported, `conditional` means support depends on the symbol variant, resolved
  current facts or DIA evidence, and editable local documentation; `-` means it
  is not currently supported. A marker describes capability, not a guarantee
  for every finding.
- Whether a warning fails CI is controlled separately by `fail-on-warning`.
- The table values are built-in profile values. Explicit values in
  `[tool.docmethis.check.severity]` override them and remain authoritative for
  every finding, including propagated and removed DIA findings.

## Diagnostic Codes

### 1xxx - Missing documentation

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `DMT-1101` | Public module has no docstring. | module | public | disabled | error | error | ✓ |
| **`DMT-1110`** | Public class has no docstring. | **class** | **public** | disabled | **error** | error | ✓ |
| **`DMT-1120`** | Public function has no docstring. | **function** | **public** | disabled | **error** | error | ✓ |
| **`DMT-1130`** | Public method has no docstring. | **method** | **public** | disabled | **error** | error | ✓ |
| **`DMT-1140`** | Public property has no docstring. | **method** | **public** | disabled | **error** | error | ✓ |
| **`DMT-1150`** | Public attribute is undocumented. | **class** | **public** | disabled | **error** | error | ✓ |
| `DMT-1201` | Protected module has no docstring. | module | protected | disabled | warning | error | ✓ |
| `DMT-1210` | Protected class has no docstring. | class | protected | disabled | warning | error | ✓ |
| `DMT-1220` | Protected function has no docstring. | function | protected | disabled | warning | error | ✓ |
| `DMT-1230` | Protected method has no docstring. | method | protected | disabled | warning | error | ✓ |
| `DMT-1240` | Protected property has no docstring. | method | protected | disabled | warning | error | ✓ |
| `DMT-1250` | Protected attribute is undocumented. | class | protected | disabled | warning | error | ✓ |
| `DMT-1310` | Private class has no docstring. | class | private | disabled | disabled | error | ✓ |
| `DMT-1320` | Private function has no docstring. | function | private | disabled | disabled | error | ✓ |
| `DMT-1330` | Private method has no docstring. | method | private | disabled | disabled | error | ✓ |
| `DMT-1340` | Private property has no docstring. | method | private | disabled | disabled | error | ✓ |
| `DMT-1350` | Private attribute is undocumented. | class | private | disabled | disabled | error | ✓ |

For `DMT-1150`, `DMT-1250`, and `DMT-1350`, Check examines class attributes and
instance attributes of every visibility. It combines the module, enclosing
class, and attribute name using the same visibility rules as other symbols; the
most restrictive visibility wins. The code and `Visibility` cell reflect that
effective attribute visibility. For example, both a public attribute in a
private class and a private attribute in any class use `DMT-1350`. The symbol
kind remains `class` because the attribute is documented in its class docstring.

### 2xxx - Parameters

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-2001`** | Parameter is undocumented. | **function**, **method**, **class** | **public**, protected, private | warning | **error** | error | conditional |
| **`DMT-2002`** | Documented parameter is absent from the signature. | **function**, **method**, **class** | **public**, protected, private | error | **error** | error | conditional |
| **`DMT-2003`** | Inconsistent parameter order. | **function**, **method** | **public**, protected, private | warning | **warning** | error | ✓ |
| **`DMT-2120`** | Parameter type is absent from the docstring. | **function**, **method** | **public**, protected, private | disabled | **warning** | error | ✓ |

`DMT-2001` is fixable for function and method findings. Its class-level
variant, emitted for an undocumented `__init__` parameter in the class
docstring, is not currently supported by Fix.

### 3xxx - Produced values

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-3001`** | Return value is undocumented. | **function**, **method** | **public**, protected, private | warning | **error** | error | ✓ |
| **`DMT-3002`** | Documented return value cannot be produced. | **function**, **method** | **public**, protected, private | warning | **warning** | error | conditional |
| **`DMT-3010`** | Return type is absent from the docstring. | **function**, **method** | **public**, protected, private | disabled | **warning** | error | ✓ |
| **`DMT-3013`** | Return annotation permits a value, but no normal return path is detected. | **function**, **method** | **public**, protected, private | disabled | **warning** | error | - |

Verify determines whether `DMT-3010` applies to an existing `Returns` section.
It does not request a type when normal return or non-None value production is
proven absent, or the annotation resolves to `None`, `Never` or `NoReturn`. Check forwards Extract's module context
for alias resolution and applies the configured severity to applicable findings;
an override cannot activate an inapplicable finding.

`DMT-3002` requires a resolved documented value promise and Extract's
`return_value_status="proven_absent"`. Explicit no-value documentation, untyped
prose and unknown facts are preserved. After removing a ghost `Returns` section,
Check does not ask for that section again through `DMT-3001`.
Method findings additionally require a known enclosing class binding; opaque
class transformations or member shadowing keep the comparison inconclusive.

`DMT-3013` (`TDV-PY-3013`) is emitted only when Extract proves that no normal return path is
reachable and Verify classifies the declared return annotation as a value or a
nullable value. This is a control-flow observation, not a claim that the Python
annotation is invalid. Decorated functions and unsupported control flow remain
unknown and are not reported.

When a function intentionally never returns normally, `typing.Never` or
`typing.NoReturn` (including resolved aliases from `typing_extensions`) expresses
that contract to type checkers; Check does not report those annotations. An
ordinary value annotation remains valid Python even if the implementation
always raises. In that case, either change the annotation to `Never`/`NoReturn`
or add the intended normal return path. Fix leaves source signatures unchanged
and reports this finding for manual correction.

### 4xxx - Exceptions

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-4001`** | Raised exception is undocumented. | **function**, **method** | **public**, protected, private | warning | **error** | error | ✓ |
| **`DMT-4002`** | Documented exception is outside documentary scope. | **function**, **method**, **class** | **public**, protected, private | error | **error** | error | conditional |
| **`DMT-4101`** | Missing description for an exception in Raises. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | conditional |
| **`DMT-4102`** | Invalid exception name in Raises. | **function**, **method** | **public**, protected, private | disabled | **warning** | error | - |
| **`DMT-4201`** | Exception exposed after a change is not aligned with Raises (DIA). | **function**, **method** | **public**, protected, private | warning | **warning** | error | conditional |
| **`DMT-4202`** | Documented exception removed from behavior (DIA). | **function**, **method** | **public**, protected, private | warning | **warning** | error | conditional |
| `DMT-4301` | Raised exception is undocumented in a class-level aggregate. | class + method | public, protected, private | disabled | warning | error | conditional |

Fix can fill an empty exception description from resolved, documentable conditions
or messages (`DMT-4101`). Missing evidence remains a refusal; existing prose is preserved.

### 5xxx - Structured objects

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-5102`** | Documented attribute is absent from the class or instance. | **class** | **public**, protected, private | warning | **warning** | error | conditional |
| **`DMT-5201`** | Method origin or override changed without corresponding documentation (DIA). | **method** | **public**, protected, private | warning | **warning** | error | conditional |
| **`DMT-5202`** | Inheritance changed without corresponding documentation (DIA). | **class** | **public**, protected, private | warning | **warning** | error | conditional |

### 6xxx - Representation and docstyles

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-6000`** | Inconsistent indentation. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-6049`** | Section is probably misspelled. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6051`** | Missing blank line. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-6200`** | Incorrect underline length. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-6201`** | Unknown section. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6202`** | Section order is invalid. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-6210`** | Missing colon in a parameter entry. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6211`** | Empty parameter name. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6212`** | Incorrect spacing after a colon. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-6218`** | Missing type for a parameter. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6220`** | Returns type and description are reversed. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |
| **`DMT-6240`** | Raises type and description are on the same line. | **function**, **method** | **public**, protected, private | disabled | **warning** | warning | - |

### 7xxx - Quality and semantics

| Code | Meaning | Symbol kinds | Visibility | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **`DMT-7001`** | Missing or empty summary. | module, **class**, **function**, **method** | **public**, protected, private | disabled | **warning** | warning | ✓ |
| **`DMT-7302`** | I/O effect changed without corresponding documentation (DIA). | **function**, **method** | **public**, protected, private | warning | **warning** | error | conditional |
| **`DMT-7303`** | Observable property changed without corresponding documentation (DIA). | **function**, **method** | **public**, protected, private | warning | **warning** | error | conditional |

## C12 Ghost Documentation

The four existing `Parameters`, `Returns`, `Raises` and `Attributes` surfaces
include inverse checks for documented elements that are absent from the matching
source model. Incomplete facts remain unknown rather than becoming an empty set.

| Code | Meaning | Target kinds | Section | Error type | Granularity | Loose | Standard | Strict | Fixable |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `DMT-3002` | Documented return value has no detected return. | function, method | Returns | ReturnsGhost | section | warning | warning | error | conditional |
| `DMT-5102` | Documented attribute is absent from the class or instance. | class | Attributes | AttributeGhost | entry | warning | warning | error | conditional |

All visibilities remain subject to `include-visibility`; an attribute uses the
effective visibility of its module, class and own name. Explicit severity
overrides can promote or disable either rule, as for existing Check rules.

`ReturnsGhost` carries `expected="no_value"` and the documented claim in
`observed`. `AttributeGhost` carries the exact name in `attribute_name` and
`observed`, and the class identity in `symbol` and `owner_symbol`. Both retain
`docstring_sha256`. These fields use the existing JSON v1 contract; a human
message is not an identity field or an instruction to delete documentation.

Fix can remove an isolated `DMT-5102` entry deterministically, without LLM calls,
after revalidating its owner, source snapshot, docstring hash and absence from the
current complete inventory. Unknown inventories, reappeared attributes and
ambiguous or grouped entries remain refused. Fix can also remove an isolated
`DMT-3002` Returns section after revalidating its value-production proof, without
discarding protected blocks or other sections.

`line_start`, `col_start`, `line_end` and `col_end` retain the symbol bounds.
`docstring_line` remains the literal anchor. When known, the additive JSON field
`annotation_line` identifies the physical source line of the stale entry, or
the section header for `DMT-3002`. `docstring_span` contains half-open character
offsets in the LF-normalized cleaned body used by `docstring_sha256`, excluding
trailing blank separators. Grouped names can share a block span while keeping
distinct semantic identities.

The `signature`, `docstring` and `precise` placements remain separate views of
the same finding. Precise text and GitHub output use the document location for
ghosts; missing-attribute findings still point to declarations. An ambiguous
duplicate entry has no invented span. Unavailable source or an escaped multiline
literal can retain a semantic span without claiming an exact physical line.
The coordinate and span fields do not participate in regression identities.

For class attributes, `owner_symbol` and `attribute_name` are supplied together.
Other class findings identify their owner through `symbol` and `symbol_kind`
without emitting an orphan `owner_symbol`.

Check 0.1.3 requires Extract and Verify >= 0.1.2 so the installed distributions
provide these facts, shared detectors and source-location helpers. The source
snapshot alone cannot upgrade dependencies installed from an older release.

Class-level parameter and aggregate-exception ghosts reuse `DMT-2002` and
`DMT-4002`, with `ParameterGhost` and `RaisesGhost` respectively. Their existing
profile values are unchanged. Constructor checks require complete source ancestry,
an explicit effective `__init__` signature and no opaque constructor binding.
Unknown parents, custom `__new__` implementations and unresolved signatures do
not authorize a guessed comparison. Fix supports both class variants by
revalidating the finding against Check's current project facts and policy before
removing an isolated entry, without LLM inference.

The aggregate exception check is enabled only by `method-exception-contract =
"class_aggregate"` together with the class/method selections. Its completeness
guard covers the effective methods. `DMT-4301` still requires only the selected
local sources; known inherited, propagated or filtered sources are retained to
avoid false absence claims. The strict documentary depth remains applicable.

For `DMT-4301`, Fix uses Check's `diagnostics.documentable_class_exceptions()`
selector to insert the missing entry deterministically. It shares the effective
local bindings, visibility, accessor and depth filters used for emission, retaining
all selected conditions and messages even when Check emits one finding per name.
An unavailable selector or a finding no longer confirmed by current policy/facts
does not authorize an edit. Other documentation and snapshot guards are preserved.

Attribute visibility combines module, class and member-name visibility. A public
class can therefore be selected as the owner of a private documented attribute
when only private visibility is enabled. Neither these filters nor accessor
selection erase members from Extract's existence inventory.

`decorator-policy = "conservative"` keeps `DMT-2002` indeterminate for opaque
decorated signatures and `DMT-5102` indeterminate for incomplete effective member
inventories. With `decorator-policy = "explicit"`, these absence claims refer to
source declarations rather than decorator-transformed runtime interfaces. A
decorated class can therefore have source-scoped `DMT-5102` findings while its
unchanged Extract `effective_attribute_inventory` is still None. The finding's
owner, entry identity, source span and docstring hash retain the same JSON v1
contract. Unknown source ancestry or incomplete declaration data do not authorize
a guessed absence comparison.

C12 covers only the existing `Parameters`, `Returns`, `Raises` and `Attributes`
verification surfaces. Recognizing a `Methods`, `Yields`, `Other Parameters` or
`See Also` heading does not provide semantic verification of that section.
