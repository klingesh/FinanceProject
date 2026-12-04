# Detecting groups of suspicious transfers

This project compares four ways to flag transfers in IBM's synthetic HI-Small banking network. A transaction classifier sees the payment in isolation. A second classifier also sees the sending and receiving accounts' prior activity. A graph neural network learns from neighbouring transfers. Hand-written rules provide an interpretable baseline.

The split is chronological. The first six days supply training examples, the next two days set model choices and alert thresholds, and the remaining days measure performance. Account features exclude other transfers in the same minute. The test set contains 1,611 labelled laundering transfers among 863,900 transfers. A detector that flags nothing would therefore look highly accurate while finding no laundering.

## Reading the results

Precision answers how many alerts identify labelled transfers. Recall answers how many labelled transfers generated an alert. Average precision summarises the ranking across thresholds. Ring recall counts a labelled attempt as found when at least half its transfers are flagged. Two attempts sharing an account can merge into one alert component. The account overlap measure penalises a component that sweeps in unrelated accounts.

Read the [chronological split](outputs/split_summary.csv) and [daily data profile](outputs/daily_profile.csv). The [walkthrough](explained_simply/README.md) explains how to interpret the four-model comparison. All figures measure behaviour on simulated transfers.

## Reproduce

Run these scripts from this folder in order. The graph network resumes training from its last checkpoint. The raw data and fitted checkpoints stay on the machine running the analysis.

```sh
python src/download_data.py
python src/data_prep.py
python src/features.py
python src/gnn.py train
python src/models.py
python src/evaluate.py
python src/rings.py
```

## Held-out results

Validation F1 selected gnn. On held-out transfers its precision was 76.5%, recall was 50.7%, and it found 79.1% of labelled attempts at the fixed threshold.

| model     |   precision |   recall |     f1 |   pr_auc |   ring_recall |
|:----------|------------:|---------:|-------:|---------:|--------------:|
| rules     |      0.0022 |   0.0472 | 0.0042 |   0.0029 |        0.0698 |
| hgb_tx    |      0.2476 |   0.27   | 0.2583 |   0.1553 |        0.4419 |
| hgb_graph |      0.4339 |   0.4053 | 0.4191 |   0.4055 |        0.6279 |
| gnn       |      0.7655 |   0.5065 | 0.6096 |   0.5932 |        0.7907 |

The [account-overlap table](outputs/account_overlap.csv) compares each labelled attempt with its closest alert component. The [model differences](outputs/metric_differences_test.csv) use paired bootstrap draws.

![Comparison of four models on held-out synthetic transfers](figures/models_on_test.png)
