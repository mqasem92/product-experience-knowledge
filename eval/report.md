# Retrieval evaluation (79 questions)

Index: 9474 chunks. Model warm-up (one-time per process): 67 ms. Relevant = expected document AND overlapping page range.

| mode | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 | doc hit@5 | p50 ms | p95 ms | top-5 context tokens |
|---|---|---|---|---|---|---|---|---|---|
| hybrid | 66% | 85% | 92% | 95% | 0.768 | 96% | 6.5 | 8.7 | 2238 |
| keyword | 57% | 78% | 84% | 90% | 0.677 | 96% | 3.9 | 6.0 | 2207 |
| semantic | 66% | 81% | 89% | 94% | 0.754 | 95% | 1.8 | 2.1 | 2221 |

## By question type (hit@5 / MRR@10)

| mode | concept | keyword |
|---|---|---|
| hybrid | 91% / 0.749 (n=44) | 94% / 0.793 (n=35) |
| keyword | 77% / 0.636 (n=44) | 91% / 0.728 (n=35) |
| semantic | 86% / 0.734 (n=44) | 91% / 0.780 (n=35) |

## Token budget (estimates, ~3.5 chars/token)

- MCP tool definitions loaded into Claude's context: ~520 tokens (once per session)
- One hybrid search, top-5: ~2238 tokens (default cap 2500)
- For comparison, reading the source document instead: ~67,759 tokens on average (largest 494,848); whole corpus ~3,862,263 tokens
- Ingestion uses 0 Claude tokens (local parsing + local embeddings).

## Misses (relevant passage not in top 5)

### hybrid (6)
- `How do I make a connection property get its value from a secrets vault?` -> rank >10; top-1: CDI_October2026_Connections_en.pdf p.881-882
- `extra user attributes coming from SAML single sign-on` -> rank >10; top-1: IICS_October2026_UserAdministration_en.pdf p.25
- `bulk import template properties for Data Quality Rule Occurrence` -> rank 6; top-1: DGC_October2026_BulkImportAssets_en.pdf p.44
- `SALESFORCE_MARKETING_CLOUD` -> rank >10; top-1: CDI_October2026_Connections_en.pdf p.745-746
- `previewing parameterized sources on a local cluster needs which staging directory` -> rank 7; top-1: CDIE_October2026_AdvancedClusters_en.pdf p.15
- `restart a failed taskflow from the step where it stopped` -> rank >10; top-1: CDI_October2026_MonitoringDataIntegrationJobs_en.pdf p.56-57

### keyword (13)
- `Which consumption meter counts rows read from database logs?` -> rank 6; top-1: IICS_October2026_OrganizationAdministration_en.pdf p.42-43
- `How do I make a connection property get its value from a secrets vault?` -> rank >10; top-1: CDI_October2026_Connections_en.pdf p.982-983
- `extra user attributes coming from SAML single sign-on` -> rank >10; top-1: IICS_October2026_UserAdministration_en.pdf p.25
- `replace the same input value with the same fake value every time when masking` -> rank >10; top-1: CDI_October2026_Tasks_en.pdf p.176-177
- `View Data Classifications feature privilege on a data set` -> rank 6; top-1: IICS_October2026_UserAdministration_en.pdf p.81-82
- `bulk import template properties for Data Quality Rule Occurrence` -> rank 9; top-1: DGC_October2026_BulkImportAssets_en.pdf p.44
- `restrict the rows a profile analyzes using conditions` -> rank >10; top-1: DGC_2026October_UnderstandingTechnicalAssets_en.pdf p.6-7
- `Data Marketplace delivery templates ACTIVE Delivery Type` -> rank >10; top-1: DMP_July2026_BulkCreateItems_en.pdf p.16
- `In Data Ingestion and Replication, how do I move assets to another organization?` -> rank >10; top-1: CMI_July2026_AssetManagement_en.pdf p.7
- `switch the target warehouse type of an application ingestion task` -> rank 6; top-1: CMI_July2026_IntroductionToDataIngestionAndReplication_en.pdf p.6
- `restart a failed taskflow from the step where it stopped` -> rank >10; top-1: CDI_October2026_MonitoringDataIntegrationJobs_en.pdf p.56-57
- `where can I see the mapping and the schedule used by a mapping task` -> rank >10; top-1: CDI_October2026_Tasks_en.pdf p.60-61
- `In Customer 360, match records from a CSV file against existing records and then import` -> rank 10; top-1: C360_October2026_Customer360SaaS_en.pdf p.172

### semantic (9)
- `Which consumption meter counts rows read from database logs?` -> rank >10; top-1: IICS_October2026_OrganizationAdministration_en.pdf p.50
- `How do I make a connection property get its value from a secrets vault?` -> rank 10; top-1: CDI_October2026_Connections_en.pdf p.174
- `approval process steps and stakeholders when someone modifies a governance asset` -> rank >10; top-1: DGC_October2026_AssetReference_en.pdf p.54-55
- `bulk import template properties for Data Quality Rule Occurrence` -> rank 10; top-1: DGC_October2026_BulkImportAssets_en.pdf p.44
- `who can tag users in comments on an order and what is in the consumer information section` -> rank 6; top-1: DMP_July2026_WorkingWithDataCollections_en.pdf p.64-65
- `/api/v2/delivery-targets` -> rank 6; top-1: DMP_October2026_(API)Reference_en.pdf p.350
- `SALESFORCE_MARKETING_CLOUD` -> rank >10; top-1: CDI_October2026_Connections_en.pdf p.745-746
- `previewing parameterized sources on a local cluster needs which staging directory` -> rank >10; top-1: CDIE_October2026_AdvancedClusters_en.pdf p.172-173
- `restart a failed taskflow from the step where it stopped` -> rank >10; top-1: CDI_October2025_Monitor_en.pdf p.61-62
