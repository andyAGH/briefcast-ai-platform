# How BriefCast AI works

**Production design.** The [public code snapshot](README.md#explore-the-public-snapshot) covers selected components. The private deployment also includes adaptive research and the roundup fallback.

BriefCast has two independent paths. A scheduled job produces episodes. When a listener refreshes the podcast, a separate API returns the latest published episodes without starting a new production run.

## AWS System Architecture

The arrows show which service initiates each request. Production writes the audio and episode records that the private feed reads.

```mermaid
flowchart TD
    subgraph Production["Daily production"]
        Schedule["EventBridge Scheduler"] -->|Daily| Workflow["AWS Step Functions"]
        Manual["Manual daily run"] --> Workflow
        Workflow --> Workers["AWS Lambda - Ingestion, editorial and research"]
        Workers -->|Read approved feeds| Sources["News publishers"]
        Workers -->|Embeddings and language models| Bedrock["Amazon Bedrock"]
        Workflow -->|Verified scripts only| Release["AWS Lambda - Release"]
        Release -->|Jasmine narration| Polly["Amazon Polly"]
    end
    subgraph Delivery["Private listening"]
        Apple["Apple Podcasts"] -->|Refresh, play or seek| API["Amazon API Gateway"]
        API --> RSS["AWS Lambda - Private RSS and audio"]
    end
    Workers -->|Articles, embeddings and edition state| DB["Amazon DynamoDB"]
    Release -->|Publish episode metadata| DB
    Release -->|Store validated MP3| S3["Private Amazon S3 bucket"]
    RSS -->|Query recent episodes or look up media| DB
    RSS -->|Read artwork or audio bytes| S3
```

## AI Processing Pipeline

Similarity identifies related reports. Evidence checks determine which details can be read aloud. The workflow can reject a long script while retaining the underlying facts for a shorter bulletin.

```mermaid
flowchart TD
    A["Eligible headlines from the last 24 hours"] --> B["Titan embeddings and semantic clustering"]
    B --> C["Rank groups against listener interests"]
    C --> D["Qwen3 proposes stories"]
    H["Publication history"] --> D
    D --> E["GPT-OSS checks proposals and Qwen3 revises"]
    E --> F["Queue accepted stories and ranked alternatives"]
    C --> F
    F --> G["Research the next candidate"]
    P["Permitted notes and licensed material"] --> G
    G --> I["Check exact excerpts and verify claims with GPT-OSS"]
    I --> J{"Below four stories with candidates and budget left?"}
    J -->|Yes| G
    J -->|No| K["Draft and audit eligible deep dives"]
    K --> L{"Any verified deep dives?"}
    L -->|Yes| S["Save passing scripts"]
    L -->|No| M{"Two eligible stories with distinct sources?"}
    M -->|No| X["No release"]
    M -->|Yes| N["Assemble and audit one six-paragraph roundup"]
    N -->|Pass| S
    N -->|Fail| X
    S --> O["Jasmine narration and audio checks"]
    O -->|Pass| R["Publish to the private feed"]
    O -->|Fail| Y["Withhold affected episode"]
```

## Daily production

1. **Reserve the edition.** Scheduled and manual daily runs share a conditional DynamoDB write keyed by topic and day. A duplicate exits before inference. The workflow freezes article IDs, a time window and a headline fingerprint so later steps can detect changed inputs.
2. **Rank the news.** Python uses cosine similarity to compare headline embeddings with each other and with listener preferences. Relevance contributes up to 55 points. Freshness, publisher diversity and agreement within a group each contribute up to 15.
3. **Review proposals.** Qwen3 235B proposes up to four stories. GPT-OSS 120B reviews them. Qwen can revise a held proposal twice. Accepted stories take priority in a queue of up to ten candidates. Ranked alternatives fill remaining places, excluding previously covered and held articles.
4. **Research claims.** The agent can request a follow-up search within permitted material. Each story needs three to six claims tied to exact excerpts, backed by a designated primary source or two distinct origins with different text. GPT-OSS checks each claim. The workflow retains up to four verified stories.
5. **Select a format.** If any deep dive passes, the workflow keeps the passing scripts. Otherwise, it tries the first eligible pair of stories for one roundup. Both formats require paragraph-level verification against cited sources.

| Release check | Deep dive | News roundup |
| --- | --- | --- |
| Evidence | At least five verified facts from two to four sources | Two stories with distinct article IDs and source URLs, up to four sources total |
| Writing | Qwen drafts and can rewrite once | Python assembles three factual paragraphs per story |
| Script length | 450-550 words | 180-400 words |
| Audio duration | 3-5 minutes | 1-3 minutes |

The release Lambda verifies the script hash, citations and prior coverage before calling Amazon Polly. It checks MP3 duration and verifies the stored bytes in private S3 before writing publication metadata to DynamoDB. An audio failure withholds the affected episode.

## Example edition

### Benchmark on 66 articles

This replay reused a frozen batch, existing Titan embeddings and previously reviewed evidence notes. It tested whether the fallback could preserve supported reporting when longer scripts failed verification.

| Stage | Measured result |
| --- | --- |
| Semantic clustering | 66 articles formed 40 groups |
| Research queue | 10 candidates evaluated |
| Evidence review | 2 stories passed and 8 lacked sufficient evidence |
| Long-form verification | Both deep dives failed |
| Automatic fallback | 1 roundup using 4 sources, 271 words and 6 verified paragraphs |

The normal run reached the fallback automatically. A separate roundup-only check produced the same script. It counts as one result.

**Estimated model cost.** At the configured token rates, research cost about USD 0.0030 and the normal script run cost about USD 0.0105. The combined estimate of USD 0.0135 excludes earlier development runs, the separate fallback check, embedding generation, narration and other AWS services.

**What this measures.** The script passed automated checks. The replay stopped before Polly and RSS publication. One saved batch cannot establish daily publication reliability, independent factual accuracy or fresh-source availability.

## Feed and archive

| Request | How it works |
| --- | --- |
| Refresh the show | The RSS Lambda validates the private feed credential and queries the DynamoDB publication index by feed and timestamp. It returns the last 168 hours, newest first. |
| Play or seek | The Lambda checks a separate media credential, looks up the episode by its exact key, and returns the requested audio bytes from S3. |
| Play a saved older episode | A valid private media link can still retrieve the audio after it leaves the listing. |

The publication index is eventually consistent, so a newly published item may take a short time to appear. The seven-day window limits the listing only. Published MP3s and episode records have no automatic expiration.

## Operational safeguards

- The research and writing task limits model calls, estimated spending and remaining execution time. Its budget covers only that task.
- Editorial functions cannot publish. The release function reads verified scripts from a saved edition. The RSS service has read-only access to published content.
- CloudWatch records candidate counts, rejection reasons and verified script counts separately from publication results. A script can pass verification and still fail audio validation.

[Explore the public code snapshot](README.md#explore-the-public-snapshot) | [Back to README](README.md)
