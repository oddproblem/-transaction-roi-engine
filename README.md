# Transaction ROI engine

Works out what each transaction returned. For every chat, claim, shipment, call or checkout it decides how the
transaction ended (success, wrong, looped, errored or no answer), adds up what it cost in infrastructure and labour,
applies the value or penalty set for that ending, and gives one ROI figure. Those figures add up by journey, channel,
team, outcome or week.

The engine knows nothing about any industry. Transaction types, outcome rules, rates and penalties live in versioned
YAML files. Seven operations ship as examples: support chatbot, voice agent, online store, insurance claims, hospital
administration, supply chain and professional services.

## Run it

Needs Python 3.10 or newer.

```
pip install -r requirements.txt
python -m demo.run        # then open http://127.0.0.1:8000
python -m pytest          # 18 tests
```

The demo loads 30 days of invented transactions into memory. Nothing is written to disk.

## How a transaction is priced

1. **Collect.** Systems send a transaction with its steps (tokens, seconds, agent minutes) and facts from business
   systems (resolved, amount). Sending the same one twice counts once.
2. **Classify.** Config rules run in order and the first match wins. The engine adds facts it can see itself, such as
   a repeated question. If rules disagree or none match, the transaction goes to a review list.
3. **Cost.** Direct use times rate, plus a share of each monthly bill. A day's slice of the bill is split by use, so
   the shares always add back to the bill.
4. **Value.** The value or penalty set for that outcome: a fixed amount, a rate on a number such as claim size, or both, with a cap.
5. **Return.** `net = value - penalty - cost` and `ROI = net / cost`. A group's ROI is its total net over its total cost.

## Decisions worth knowing

- **Truth can arrive late.** A reopened ticket turns a success into a wrong outcome. The old receipt stays and a new
  revision is added with the reason.
- **Config is versioned by date.** A transaction uses the version in force on its day. A price change never rewrites
  history, and the engine refuses to overwrite a version.
- **Loops are found without a model call.** Messages are compared by character 3-grams and cosine similarity, which is
  free, fast and repeatable.
- **Rules are data.** Conditions are parsed, never executed as code.

## Add an industry

Add `configs/<name>/v1.yaml`. Name the cost drivers and rates, then the transaction types and their outcomes. No code
changes. A test checks that the engine's code names no industry.

## API

| Call | Purpose |
| --- | --- |
| `POST /api/transactions` | Send a list of transactions |
| `POST /api/transactions/{id}/signals` | Add a fact that arrived later |
| `GET /api/transactions/{id}` | Receipt with every revision |
| `GET /api/rollup?by=channel&industry=chatbot` | Totals by journey, channel, team, type_label, outcome, day or week |
| `POST /api/what-if` | Reprice history with a draft config, saving nothing |

## Limits

- The data is invented. On it, 96.7% of outcomes match the hidden truth. That tests the rules. It says nothing about real traffic.
- A wrong outcome that nobody reports looks like a success. Real use needs a small random sample checked by hand.
- Loop detection compares wording, so it misses a question rephrased completely. Embeddings would be the next step.
- Late facts reprice a whole day, because shared bills are split by day. That is fine for a prototype on SQLite. At
  volume it would become a nightly job on a column store.
