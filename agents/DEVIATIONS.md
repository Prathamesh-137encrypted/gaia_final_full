# Deviations from / clarifications of docs/CONTRACTS.md

None of these change a field the backend or app depends on; they are additions or choices where the contract was silent.

1. **Extra open endpoint `GET /health`** (no auth, `{status, version}`) for process supervision. `/readiness` and
   `/capabilities` DO require the service key (the contract lists them under the service key). `/docs`, `/redoc` and
   `/openapi.json` are disabled.
2. **Extra keys in `/capabilities`:** `semantic_search` (true only when the farm DB, the knowledge view AND the
   embedding service are all available) and `classifier` (`{enabled, reason}`). Contract keys are unchanged.
3. **Half-open time ranges `[start, end)`** everywhere (consistent with windows `[window_start, window_end)`), so a
   reading exactly at `end` belongs to the next window.
4. **`observations[].basis` can also be `"mixed"`** (closed windows + raw readings for the open/partial window).
   The contract enum lists `windows_weighted|raw|latest|coverage`.
5. **Pooled std** over windows is computed from each window's `count`, `mean_value` and `std_value`, assuming the
   backend view's `std_value` is the *population* standard deviation (`sqrt(sum_sq/n − mean²)`).
6. **Chart `band` for gauges** carries `{key,label,tone,min,max}` (min/max = the sensor's valid range or 0–100 for the
   Agent B confidence gauge). Agent B adds a confidence gauge chart. `details.extra` carries diagnostics
   (image quality, uncertainty decision, classifier info, second opinion, repair flags).
7. **SSE:** `error {reason}` is sent instead of `final` when the run ends with `status:"error"`; otherwise exactly one
   `final`. Stage names are exactly `translating|planning|querying|searching|writing`.
8. **`farm_id` comparison uses a bound text parameter** (psycopg sends it untyped), so the backend may type the column
   as `uuid` or `text`.
9. **Embedding endpoint errors:** `404/501/503` from `/internal/v1/embed` are treated as
   `embedding_model_not_configured`; other failures as `embedding_unavailable`. Either way lexical search keeps
   working and the response is flagged with the `partial` badge + a warning (status stays `ok`).
10. **Request `language` wins** over `context.language` if they differ. History is expected in English (contract);
    the agent does not translate history.
11. **Translation provider `gemini`** calls the Gemini REST API directly (not through the chat router); it only ever
    receives the user's question or the LLM advice text (numbers/units/names replaced by placeholders), never tool data.
12. **Model ids are never defaulted:** `GAIA_GEMINI_MODEL` must be set; the default local model name is only a label for
    llama-server.
13. **Python 3.14 pinned set** in `requirements.txt` (all installed and imported on 3.14.x/Windows). `pgserver` is not
    used (no 3.14 wheel); tests use a real PG18 dev cluster instead.
14. **DB tests depend on the backend dev cluster** (`backend/.devpg`, port 54329, trust auth). They create and drop
    only their own database `gaia_agents_test` and the role `gaia_agents_test_reader`.
