# How BriefCast AI works

BriefCast has two independent paths. A scheduled job produces episodes. When a listener refreshes the podcast, a separate API returns the latest published episodes without starting a new production run.

## AWS System Architecture

The arrows show which service initiates each request. Production writes the audio and episode records that the private feed reads.

```mermaid
flowchart TD
    subgraph Production["Daily production"]
        Schedule["EventBridge Scheduler"] -->|06:00 Singapore time| Workflow["AWS Step Functions"]
        Manual["Manual daily run"] --> Workflow
        Workflow --> Workers["AWS Lambda · Ingestion and editorial"]
        Workers -->|Read approved feeds| Sources["News publishers"]
        Workers -->|Embeddings and language models| Bedrock["Amazon Bedrock"]
        Workflow -->|Verified scripts only| Release["AWS Lambda · Release"]
        Release -->|Jasmine narration| Polly["Amazon Polly"]
    end
    subgraph Delivery["Private listening"]
        Apple["Apple Podcasts"] -->|Refresh, play or seek| API["Amazon API Gateway"]
        API --> RSS["AWS Lambda · Private RSS and audio"]
    end
    Workers -->|Articles, embeddings and edition state| DB["Amazon DynamoDB"]
    Release -->|Publish episode metadata| DB
    Release -->|Store validated MP3| S3["Private Amazon S3 bucket"]
    RSS -->|Query recent episodes or look up media| DB
    RSS -->|Read artwork or audio bytes| S3
```

## AI Processing Pipeline

The first stage compares headlines by meaning. The editorial stage checks what the sources actually support. Each proposal must pass its own evidence and script checks before narration.

```mermaid
flowchart TD
    Batch["Eligible headlines from the last 24 hours"] --> Titan["Amazon Titan embeddings"]
    Titan --> Group["Group related headlines by cosine similarity"]
    Pref["Listener preference embeddings"] --> Rank["Rank groups by semantic preference match and story quality"]
    Group --> Rank
    Rank --> Editor["Qwen3 235B proposes up to four episodes"]
    History["Published episode history"] --> Editor
    Editor --> Verify{"Does GPT-OSS 120B find support for each claim?"}
    Verify -->|Needs revision| Limit{"Fewer than two revisions?"}
    Limit -->|Yes| Revise["Qwen revises the proposal"]
    Revise --> Verify
    Limit -->|No| Skip["Skip this proposal"]
    Verify -->|Yes| Research["Check permitted sources and primary references"]
    Research --> Evidence{"Enough evidence for a script?"}
    Evidence -->|No| Skip
    Evidence -->|Yes| Script["Qwen drafts a script with citations"]
    Script --> Check{"Does the script pass GPT-OSS and citation checks?"}
    Check -->|No verified draft| Skip
    Check -->|Yes| Voice["Amazon Polly narrates with Jasmine"]
    Voice --> Publish["Validate the MP3 and publish to the private feed"]
```

## Daily production

1. **Reserve the edition.** EventBridge Scheduler starts a Step Functions workflow daily at 06:00 Singapore time. A conditional DynamoDB write reserves the topic and calendar day. A duplicate trigger exits before paid processing.
2. **Freeze the input.** Lambda reads the previous 24 hours of permitted feeds and records article IDs, a cutoff time and a fingerprint of the headlines. The coordinator filters stored publication dates before fingerprinting because a feed can resurface an older URL. The embedding worker independently verifies the window, fingerprint and input limits. Incomplete coverage stops the run before inference. A quiet day can end without publishing.
3. **Choose stories.** Amazon Titan embeds new or changed headlines. Python compares vectors using cosine similarity and ranks groups by listener preferences, freshness, publisher diversity and coherence. Qwen proposes up to four episodes using the eligible articles and publication history.
4. **Check evidence.** GPT-OSS checks each claim against its cited article. Qwen can revise held proposals twice. Research checks relevance, primary references and eligible licensed material. A headline alone cannot support a full script.
5. **Produce audio.** Qwen drafts a script with paragraph-level citations. GPT-OSS checks each paragraph. A rejected script can receive one correction and a fresh audit. Only passing scripts reach Amazon Polly. Jasmine narrates the episode, and the release function checks that the MP3 lasts three to five minutes.
6. **Publish.** The release function writes the audio to private S3 and verifies the stored bytes before adding the episode to DynamoDB. Stable episode IDs and conditional writes prevent duplicate listings.

## Example edition

Suppose two stories describe changes to email authentication and file sharing at the same cloud provider. A third covers an unrelated consumer app. The editor pairs the first two and leaves the third out. If both primary references support the script and the audio passes validation, the listener gets one episode. If the evidence is insufficient, that story is skipped and the remaining candidates can continue.

## Feed and archive

| Request | How it works |
| --- | --- |
| Refresh the show | The RSS Lambda validates the private feed credential and queries the DynamoDB publication index by feed and timestamp. It returns the last 168 hours, newest first. |
| Play or seek | The Lambda checks a separate media credential, looks up the episode by its exact key, and returns the requested audio bytes from S3. |
| Play a saved older episode | A valid private media link can still retrieve the audio after it leaves the listing. |

The publication index is eventually consistent, so a newly published item may take a short time to appear. The seven-day window limits the listing only. Published MP3s and episode records have no automatic expiration.

## Code boundaries

[Workflow definition](ops/deploy.py) Â· [Edition state](src/briefcast/pipeline/workflow.py) Â· [Script verification](src/briefcast/editorial/autonomy.py) Â· [Release](src/briefcast/delivery/release.py) Â· [Private RSS](src/briefcast/delivery/private_feed.py)

The editorial functions have no publishing authority. The release function reads a saved edition and checks its evidence references and script digest before narration. The RSS service only reads published content. Treat subscription links and QR codes as credentials.

## Lambda diagnostics

Each technology Lambda writes to its CloudWatch log group with 14-day retention. The coordinator logs candidate, eligible and out-of-window counts without article content.

[Back to README](README.md)
