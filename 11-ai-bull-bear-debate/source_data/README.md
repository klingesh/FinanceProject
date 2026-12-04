# Sources for the local debate

| Evidence | Location and use |
|---|---|
| Select Sector SPDR Trust portfolio report | [March 2024 report](ssga/semiannual_2024-03-31.htm) supplies the largest security per sector fund. [SEC original](https://www.sec.gov/Archives/edgar/data/1064641/000119312524152679/d741628dncsrs.htm) |
| SEC EDGAR submissions and filing HTML | [Filing index](../data/filings.csv) records issuer CIK, accession, form, primary document, reporting period and filing date. [Extracted text](../data/sections) is the source for the excerpt generator. |
| SEC Company Facts | [Selected facts](../data/xbrl_facts_used.csv) retain numeric observations from the evidence accessions. Use the CIK to rebuild the full Company Facts response. |
| Yahoo Finance | The dated files in [daily prices](yahoo_finance/) cover the historical sample. [Adjusted closes](../data/prices_adj_close.csv) supply the subsequent return comparison. |
| Local language model | Llama 3.1 8B Instruct through Ollama. [Publisher's model card](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct) |

The [download log](download_log.csv) records individual retrievals. To resolve an SEC document, combine the CIK without leading zeros, the accession without hyphens and the primary document name under the SEC Archives edgar/data path.
