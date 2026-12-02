# Sources and access

IBM's HI-Small transaction file supplies timestamped transfers, account identifiers, amounts, currencies, payment format and a binary synthetic laundering label. Its companion pattern file groups transactions into simulated attempts. The [source metadata](datasets/ibm_amlworld/kaggle_dataset_metadata.json) and [download log](download_log.csv) record the dataset version, file hashes and retrieval details. Run `python src/download_data.py` to obtain the large originals. [IBM AML dataset](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml)

The dataset has a higher laundering prevalence than its LI-Small counterpart. Results in this project apply to HI-Small.
