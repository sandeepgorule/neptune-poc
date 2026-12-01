# Neptune POC: local Docker edition

A hands-on kit for learning Amazon Neptune's Gremlin API on your laptop, with no AWS account or cost.
The same Python code runs unchanged against a real Neptune cluster when you're ready.

## What this is (and isn't)

Amazon Neptune is a managed AWS service. **No official local Neptune image exists.** This kit uses
**Apache TinkerPop Gremlin Server**, the reference implementation of the Gremlin language Neptune speaks,
set up to mimic Neptune where it can:

| Neptune behaviour | Mimicked locally? |
|---|---|
| Gremlin over WebSocket on port 8182, path `/gremlin` | Yes |
| String vertex/edge IDs you supply yourself | Yes |
| Default vertex-property cardinality = **set** | Yes |
| Bulk-loader CSV format (`~id`, `~label`, `name:Type(single)`) | Yes, same files, loaded via Gremlin |
| TinkerPop 3.7 steps (`mergeV`, `mergeE`, etc.) | Yes |
| Durable storage, replicas, failover, backups | No (in-memory; data is gone on restart) |
| IAM auth, VPC-only access, TLS | No (code path included in `connection.py`, not exercised locally) |
| Bulk Loader from S3, Streams, `explain`/`profile` endpoints, Neptune ML | No |
| openCypher & SPARQL on the same data | No (Gremlin only) |
| Neptune restrictions (no lambdas/Groovy scripts, no `io()` step, transaction semantics, query timeouts) | **No.** TinkerGraph is more permissive. Something that works here might be rejected by Neptune. |

**What you can learn locally:** graph data modelling, Gremlin traversals, the Neptune CSV format,
idempotent upsert patterns, and the app connection code. **What you can't:** performance, scaling,
security, or operational behaviour. That needs a real cluster (see "Graduating to real Neptune").

## Prerequisites
- Docker Desktop (running)
- Python 3.9+

## Run it

```bash
docker compose up -d                 # starts Gremlin Server on localhost:8182
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python scripts/load_csv.py --reset   # loads data/*.csv (28 vertices, 156 edges)
python scripts/queries.py            # 13 guided queries with output
```

Stop with `docker compose down`.

### Interactive console (optional)
```bash
docker run -it --rm --network host tinkerpop/gremlin-console:3.7.3
gremlin> :remote connect tinkerpop.server conf/remote.yaml
gremlin> :remote console
gremlin> g.V('TPA').out('route').values('code')
```
(On macOS, if `--network host` doesn't connect, edit `conf/remote.yaml` in the console to use `host.docker.internal`.)

## The sample data

A small version of the air-routes graph that AWS uses in its own Neptune tutorials:

- **20 airport vertices** (US, Europe, Middle East, India, Asia) with `code, city, country, lat, lon, runways`
- **8 country vertices**
- **136 `route` edges** (both directions) with `dist` in miles
- **20 `contains` edges** country → airport

```
(country)-[:contains]->(airport)-[:route {dist}]->(airport)
```

`data/vertices.csv` and `data/edges.csv` are valid **Neptune bulk-loader files**. On real Neptune you'd
upload them to S3 and call the loader API instead of running `load_csv.py`.

## What the queries teach (`scripts/queries.py`)

1. Group counts by label
2. Lookup by ID (the fastest access path on Neptune)
3. Property filters
4. One-hop neighbours
5. Filtering on edge properties
6. Two-hop reachability, excluding direct routes
7. Path enumeration
8. Shortest path by hops with `repeat()/until()/simplePath()`
9. Weighted paths (summing edge distances)
10. Degree centrality / hub ranking
11. Traversing a second relationship type
12. **The set-cardinality gotcha** and how `property(single, ...)` fixes it
13. Write, read, and delete inside one session

## Banking sample: customers, accounts, cards (`data/banking`)

```bash
python scripts/load_csv.py --reset --data data/banking
python scripts/banking_queries.py
```

```
(Customer)-[ROLE {status, since, until}]->(Account {category})
(Account)-[HAS_CARD]->(Card)<-[CARDHOLDER_OF]-(Customer)     (Card)-[REPLACES]->(Card)
(Account)-[REPAYS_FROM | SECURED_BY]->(Account)
```

| Category | Meaning | Allowed roles besides `PRIMARY_HOLDER_OF` |
|---|---|---|
| `CRD` | Credit card | `SUPP_HOLDER_OF` |
| `LON` | Loan | `CO_BORROWER_OF`, `GUARANTOR_OF` |
| `MTG` | Mortgage / home loan | `CO_BORROWER_OF`, `GUARANTOR_OF` |
| `CSA` | Current / savings | `JOINT_HOLDER_OF`, `NOMINEE_OF` |
| `TDA` | Term deposit | `JOINT_HOLDER_OF`, `NOMINEE_OF` |

Closed relationships keep their edge with `status='closed'` and `until`, so queries filter on `status='active'`.
`banking_queries.py` ends with data-quality checks (one active primary per account, role allowed for
category, cardholder is a party on the account) that should each print `(none)`.

## Graduating to real Neptune

1. Create a Neptune cluster (Serverless is the easiest starting point) in a VPC. Neptune is **not reachable
   from the public internet**, so you connect from an EC2 instance, Cloud9-style environment, or a
   SageMaker notebook in the same VPC (or via a bastion/SSM tunnel).
2. Upload `data/*.csv` to S3 and run the bulk loader:
   ```bash
   curl -X POST https://<endpoint>:8182/loader -H 'Content-Type: application/json' -d '{
     "source": "s3://<bucket>/neptune-poc/", "format": "csv",
     "iamRoleArn": "arn:aws:iam::<acct>:role/<NeptuneLoadFromS3>", "region": "<region>",
     "failOnError": "TRUE", "updateSingleCardinalityProperties": "TRUE"}'
   ```
3. Point the same scripts at it:
   ```bash
   export NEPTUNE_ENDPOINT=<cluster-endpoint>  NEPTUNE_IAM=1  AWS_REGION=<region>
   python scripts/queries.py
   ```
4. Try what local can't show: `%%gremlin profile` in a Neptune notebook (AWS graph-notebook), openCypher
   queries over the same data, and reader-endpoint load balancing.
5. **Delete the cluster when you're done.** Neptune bills while it runs, including Serverless at its minimum capacity.

## Files

```
docker-compose.yml                    Gremlin Server 3.7.3 on :8182
conf/tinkergraph-neptune.properties   Neptune-like settings (string IDs, set cardinality)
data/vertices.csv, data/edges.csv     Neptune bulk-load format
scripts/connection.py                 Local or Neptune (+ IAM SigV4) connection
scripts/load_csv.py                   Neptune CSV -> mergeV/mergeE upserts, batched
scripts/queries.py                    Guided query tour
data/banking/*.csv                    Customer / account / card sample (Neptune bulk-load format)
scripts/banking_queries.py            Relationship, exposure and data-quality queries on it
```


## Sandeep comments
# python3 -m venv .venv && source .venv/bin/activate
# python scripts/load_csv.py --reset  
# python scripts/queries.py

# python scripts/load_csv.py --reset --data data/banking
# python scripts/banking_queries.py 