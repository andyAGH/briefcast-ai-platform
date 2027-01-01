# BriefCast AI

**AI-powered news-to-podcast platform deployed on AWS**

![Python](https://img.shields.io/badge/Python-3.13%20%7C%203.14-3776AB) ![AWS](https://img.shields.io/badge/AWS-Serverless-232F3E) ![Bedrock](https://img.shields.io/badge/Amazon-Bedrock-007F86)

BriefCast turns technology reporting into a personalised podcast for Apple Podcasts. Each morning, it reviews the previous 24 hours of news and decides whether the evidence supports a deep dive, a short roundup or no release.

> **Public preview only.** I deploy BriefCast to AWS from a separate private repository. This repository contains a Python snapshot and offline tests. The diagrams describe the deployed system, including the research agent and roundup fallback, which are absent from this snapshot.

[System Architecture](ARCHITECTURE.md#aws-system-architecture) | [AI Processing Pipeline](ARCHITECTURE.md#ai-processing-pipeline) | [Benchmark](ARCHITECTURE.md#example-edition) | [Feed and archive](ARCHITECTURE.md#feed-and-archive)

## From headlines to headphones

1. **Find relevant stories.** Amazon Titan embeds headlines and listener interests. Python uses cosine similarity to group related coverage and rank it by relevance, freshness and source diversity.
2. **Check the evidence.** Qwen3 proposes stories with publication history in view. A research agent searches permitted material for supporting excerpts and can try alternative stories. GPT-OSS independently checks the claims and each script paragraph.
3. **Choose a format.** The workflow can release up to four deep dives lasting 3 to 5 minutes each. If none passes, it can assemble one roundup lasting 1 to 3 minutes from two verified stories. A failed roundup ends the run without publication.
4. **Deliver the audio.** Amazon Polly narrates approved scripts with Jasmine. A separate API serves the last seven days of episodes from private storage. Refreshing the podcast never starts a new AI run.

## Benchmark

In a replay of **66 articles**, both long-form scripts failed verification. BriefCast used the supported facts to assemble **one 271-word roundup**. All six paragraphs passed. The replay ended before audio generation and publication.

[See the candidate counts, estimated model costs and limitations](ARCHITECTURE.md#example-edition)

## Run the offline tests

Use Python 3.13 or 3.14. From the repository root in PowerShell, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[aws]"
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

The tests use synthetic data and require no AWS credentials, news feeds or subscription links. The saved production inputs for the benchmark are private.

## Explore the public snapshot

| Directory | Responsibility |
| --- | --- |
| [Sources](src/briefcast/sources/) | Fetch approved feeds, filter articles and check permission to use evidence |
| [Ranking](src/briefcast/ranking/) | Reuse embeddings and group articles by similarity |
| [Editorial](src/briefcast/editorial/) | Select stories, check citations, revise proposals and verify scripts |
| [Pipeline](src/briefcast/pipeline/) | Reserve a daily edition and record its outcome |
| [Delivery](src/briefcast/delivery/) | Narrate scripts, publish audio and serve private RSS |
| [Operations](ops/) | Build Lambda packages, deploy the workflow, migrate the index and manage scheduling |
| [Tests](tests/) | Check behavior and Lambda package imports offline |
| [Tools](tools/) | Run comparisons and development utilities separately from the scheduled pipeline |

The [local preview](src/briefcast/preview/) and [manual edition handlers](src/briefcast/manual/) are optional. The scheduled workflow does not depend on them.

## Security and deployment

The production deployment uses private configuration. Running the offline tests is sufficient to explore this snapshot. Deployment scripts can change cloud resources and incur charges.

Treat subscription links, media links and QR codes as credentials. Keep them out of logs, screenshots and issue reports. Keep publisher settings, preferences, deployment archives and generated media outside Git.
