# Model card: delivery delay

## What it predicts

For a shipment 30 days before its scheduled delivery:

1. The probability that it is delivered after the scheduled date.
2. If late, how many days late, as a log-normal distribution.

Together they feed the schedule simulation as "late delivery pattern learned from history".

## Data

USAID Supply Chain Management System delivery history: 10,324 order lines, 2006 to 2015, 72 direct suppliers and regional hubs, 43 countries. Lines that travelled together share one outcome, so they are merged into 7,030 shipments. Training on lines would leak the answer between rows. 11% of shipments were late.

`backend/ml/prepare_dataset.py` rebuilds `backend/data/scms_shipments.csv.gz` from the raw file.

## Method

- **Features** describe the last 12 months for the supplier, the destination, the pair of them (the lane) and the transport mode, plus lead time, value, weight and order lines. Thin histories are pulled towards the network average. Only deliveries completed before the forecast date count, and a test enforces it.
- **Classifier**: LightGBM, constrained so that a worse record can never lower the risk. Its log-odds are averaged with the lane's own late rate. Lateness in this data went from 2% of shipments in 2008 to 22% in 2011 and 7% in 2012, and trees cannot predict above the levels they were trained on. The lane rate carries the model through those shifts.
- **Upper bound on delay**: conformal calibration on the previous 12 months.
- **Explanations**: exact TreeSHAP values.

## Evaluation

Features, tree size and the blend were chosen on 2011 to 2013. An early prototype was also scored on 2014 and 2015 before the final features existed, but no choice was based on that. The results below replay 2014 Q1 to 2015 Q3 with a refit at the start of every quarter.

| | ROC AUC | Average precision | Brier | Log loss |
|---|---|---|---|---|
| Model | 0.813 | 0.346 | 0.110 | 0.349 |
| Lane's own late rate | 0.791 | 0.330 | 0.117 | 0.377 |
| Network late rate | 0.525 | 0.163 | 0.133 | 0.435 |

Gain over the lane's own late rate, with 95% bootstrap intervals:

- ROC AUC: +0.022 (0.007 to 0.036)
- Brier score: -0.006 (-0.008 to -0.005), lower is better
- Average precision: +0.017 (-0.004 to 0.043), which includes zero

The riskiest fifth of shipments holds 47% of the late ones. The 90% upper bound on delay held 94% of the time, so it is slightly cautious.

## Limits

- **Different goods.** The training data is health supplies. Keel applies it to heavy equipment, using only features that carry over. Weight, value and lead time are often outside the training range; the console says so and lowers its confidence.
- **Safest shipments look slightly riskier than they are.** Predictions of 4% to 9% were late 1% to 3% of the time.
- **Demo suppliers are fictional**, so predictions in the demo show how the model behaves, not how it performs. Before real use, measure it on your own deliveries.
- **Simulation spreads are judgement.** There is no public dataset of milestone overruns for engineered equipment. The values are in `backend/ml/schedule.py`, and the costs and effects of mitigations in `backend/ml/mitigation.py`.
