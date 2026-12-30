# BriefCast AI

**AI-powered news-to-podcast platform deployed on AWS**

![Python](https://img.shields.io/badge/Python-3.13%20%7C%203.14-3776AB) ![AWS](https://img.shields.io/badge/AWS-Serverless-232F3E) ![Bedrock](https://img.shields.io/badge/Amazon-Bedrock-007F86)

BriefCast turns a day of technology reporting into personalised audio briefings. A listener subscribes once in Apple Podcasts. Each morning, the production workflow checks approved sources, groups related headlines and publishes only episodes that pass evidence, script and audio checks.

> **Public preview only.** I deploy the production application to AWS from a separate private repository.

This snapshot includes the Python implementation, architecture diagrams and offline tests. It excludes production credentials, publisher endpoints, private preferences, subscriber links and generated media.

[System Architecture](ARCHITECTURE.md#aws-system-architecture) | [AI Processing Pipeline](ARCHITECTURE.md#ai-processing-pipeline) | [Example edition](ARCHITECTURE.md#example-edition) | [Feed and archive](ARCHITECTURE.md#feed-and-archive)

## From headlines to headphones

1. **Find related stories.** Amazon Titan embeddings and cosine similarity group related headlines and match them to listener interests.
2. **Check the reporting.** Qwen3 proposes episodes using publication history. GPT-OSS checks claims against the evidence and flags proposals for revision. A story can be skipped if the sources cannot support a script.
3. **Publish verified episodes.** Amazon Polly narrates the scripts. The release function stores validated MP3s in S3 and records publication metadata in DynamoDB.
4. **Serve the private feed.** API Gateway and Lambda return the latest seven days of episodes and support seeking through audio. Refreshing the feed never starts an AI job.

## Run the offline tests

Use Python 3.13 or 3.14. From the repository root in PowerShell, run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[aws]"
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

The tests use synthetic data and require no AWS credentials, news feeds or subscription links.

## Find the code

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

The offline tests use synthetic data. Deployment scripts target an existing AWS environment and can change permissions, start scheduled work and incur charges. Review the target account, region and resource names before running them. Use temporary credentials and keep deployment permissions separate from runtime roles.

Private subscription and media URLs grant access to anyone who has them. Keep request paths, headers and response bodies out of logs, screenshots and issue reports. If a link is exposed, rotate the affected credentials and replace the subscription.

Run `python -m ops.build --help` in the activated environment to inspect offline packaging options. Live runs require private configuration and can publish to the feed.

Keep source settings, preferences, subscription links, QR codes, credentials and generated media outside Git. Deployment archives can contain private configuration. Store them under the ignored `local/` directory.
