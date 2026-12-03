# Saturation — architecture

Previous: [README](README.md). Next: [Low-level design](low-level-design.md).

## 4. Internal structure

| Component | Location | Does |
|---|---|---|
| Policy | `contracts/saturation/campaign-spend-response.yaml`, loaded by `adapters/outbound/saturation_policy.py` | Every gate value, reason, refusal, label, horizon and store size |
| Weekly folds | `domain/saturation/weekly.py`, `overlap.py` | Fold daily reads into 52 week sums per campaign; join campaigns sharing attributed products into overlap groups |
| Fit and gates | `domain/saturation/fit.py` | Fit `ln sales = ln a + b ln spend`, run the gates in policy order, draw 200 deterministic bootstrap draws |
| Records and shards | `domain/saturation/store.py` | Round each record once; hash records into curve shards with an exact codec |
| Readout and simulation | `domain/saturation/readout.py`, `simulate.py` | Build the block and readouts; project a cut, add or move from stored draws |
| Bake | `adapters/jobs/preset_artifact_publisher/campaign_artifact_renderer.py`, `campaign_source.py` | Run the reads, fit once per variant, write the block in each filter body and the curve shards as siblings of the revision |
| Read port | `ports/outbound/spend_response.py`, `adapters/outbound/spend_response_store.py` | Read one campaign's record of a given revision through the page's serving gate and attested custody |
| Page route | `adapters/inbound/presentation_handlers/handler.py` | Redeem the served row capability and answer a readout or change |
| Chat tools | `adapters/inbound/tool_handlers/spend_response.py` | Resolve a campaign name, read the current record and answer with mandatory qualifiers |
| Dialog | `frontend/components/SpendResponseDialog.tsx` | Show the block, readout and simulator from served figures |

## 5. Key runtime flow

1. A Campaigns bake resolves the span: complete ISO weeks inside the common published coverage, ending at least the 30-day restatement window before the last data day, at most 52.
2. It reads weekly spend and attributed sales per campaign, and attributed sales per campaign and product, from CURRENT publications. A refused read withholds every campaign (`history_unavailable`) or leaves every move unverified; the Campaigns page itself is never refused.
3. It fits each campaign once and writes the block in every filter body and the curve shards beside the revision's other siblings, all attested before the pointer moves.
4. The page route redeems the row capability, checks the block's revision, and reads that campaign's record; chat reads the current revision for a resolved name. Both answer through the same builders.
5. Nothing is refit at request time. A revision that is no longer current answers `revision_changed`.
