# Earnings call stress detector (India)

The method was recorded before downloading returns. The estimates below use calls that passed the audio, alignment and market-data checks.

## The question

Does the way management sounds on an earnings call (voice stress) or what they say (text tone) predict the share's move in the days after the call, beyond the reaction to the results themselves?

## What the project shows

- Building a dataset from exchange filings: the NSE corporate-announcements API, reading links and dates from PDF letters (PyMuPDF), unwrapping e-mail safety links, crawling company pages for direct media files, and a download manifest with SHA-256 checksums.
- Speech-to-text on a 4 GB laptop GPU with faster-whisper, choosing the model size by a fixed rule on word error rate and speed.
- Speaker labels without a diarisation model: a word-level sequence alignment of Whisper's timed words to the official transcript, which names every speaker.
- Voice signal processing: pitch with the pYIN algorithm, pauses and loudness from frame energy, jitter with Praat.
- Text classification with FinBERT, checked on hand-written sentences.
- An event study: abnormal returns against the NIFTY 50, with day 0 set from the call's start time so that no window starts before the call.
- Honest inference: a pre-registered design, regressions with standard errors clustered by date, Holm correction for 8 tests, rank correlations and cluster-bootstrap tercile sorts.
- Reproducible Python: typed modules in `src/`, resumable one-file-per-call jobs, an executed notebook, PASS/FAIL validation checks and a script that ties every number in this README to `outputs/`.

## Data and sources

| Item | Detail | Source |
|---|---|---|
| Disclosure rule | SEBI's listing rules, Regulation 46(2)(oa): audio recordings of earnings calls must be on the company website "before the next trading day or within twenty-four hours" of the call, video within 48 hours, and transcripts within five working days, also filed with the exchanges | [SEBI (LODR) Regulations, 2015, consolidated text amended up to 15-Oct-2026](https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1792664915776.pdf), PDF pages 89-90, downloaded 22-Nov-2026; text extract in `data/sebi_lodr_reg46_2_oa.txt` |
| Companies | NIFTY 50 and NIFTY Next 50 members, minus the 22 companies used in Projects 1-10: 84 companies (`data/universe.csv`) | [NIFTY 50 list](https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv) and [NIFTY Next 50 list](https://www.niftyindices.com/IndexConstituent/ind_niftynext50list.csv), NSE Indices, downloaded 22-Nov-2026 |
| Call letters and transcripts | Every announcement of the 84 companies from 1-Jul-2025 to 21-Nov-2026; letters giving the recording link, schedule letters with the start time, and the transcripts | [NSE corporate announcements](https://www.nseindia.com/companies-listing/corporate-filings-announcements) (API `www.nseindia.com/api/corporate-announcements`), PDFs from `nsearchives.nseindia.com`, downloaded 22-Nov-2026 to 01-Dec-2026 |
| Recordings | Direct audio or video files on the companies' own websites only (no YouTube, no players, no logins); one file per call, kept on the author's PC | Company websites; every URL, size and checksum in `data/recordings_manifest.csv` |
| Prices | Daily adjusted closes of each stock (`<SYMBOL>.NS`) and the NIFTY 50 (`^NSEI`), 2-Jun-2025 to 20-Nov-2026 | Yahoo Finance via yfinance 1.7.0, downloaded 01-Dec-2026 (`source_data/yahoo_finance/metadata.json`) |

Every external file is indexed in [`source_data/README.md`](source_data/README.md). The recordings, the exchange letters and the transcript PDFs stay on the author's PC (the recordings are copyrighted audio; the PDFs total several hundred MB); the text the analysis uses is published in `data/`. A plain-language walk-through is in [`explained_simply/README.md`](explained_simply/README.md).

## Method (pre-registered on 22-Nov-2026, before looking at any returns)

### Hypotheses
- H1 (voice): a higher Q&A stress score is followed by a different abnormal return over days +2 to +5 and +2 to +20, after controlling for the day 0 to +1 abnormal return. Two-sided test; the expected sign is negative.
- H2 (text): a higher Q&A net tone (FinBERT) is followed by a different abnormal return over the same windows, same control. Two-sided test; the expected sign is positive.
- Secondary: the same tests with the prepared-remarks measures.

### Sample rules
1. Companies: NIFTY 50 and NIFTY Next 50 members (NSE Indices lists downloaded 22-Nov-2026), minus the 22 companies used in Projects 1-10.
2. Calls: each company's quarterly results call for the six fiscal quarters Q1 FY2026 (Apr-Jun 2025) to Q2 FY2027 (Jul-Sep 2026), held up to 20-Nov-2026.
3. A call is usable only if the exchange letter (or the company page it links to) gives a direct audio or video file that can be downloaded without login, registration or bypassing a player, not on YouTube or a platform whose terms forbid downloading; the official transcript exists; and the call is in English. Every unusable call is listed with its reason.
4. If more than 200 calls are usable, or transcription would take more than about 6 hours, the oldest fiscal quarter is dropped, and so on until both limits hold.
5. Calls where less than 50% of the official transcript's words can be matched to the Whisper words are dropped.
6. Voice features use CEO, MD and CFO speakers only (titles as printed in the transcript). A speaker needs at least 30 seconds of aligned speech in a section, and at least 3 calls with features in that section to get z-scores.
7. A call enters a window's test only if the whole window lies inside the price data (last close 20-Nov-2026).

### Timing and returns
- Day 0 is the call date if the call started before the 15:30 IST close, else the next NSE trading day. If the start time cannot be found, day 0 is the next trading day (so no window can start too early).
- Daily return R_t = AdjClose_t / AdjClose_(t-1) - 1, from Yahoo Finance (`<SYMBOL>.NS`; NIFTY 50 = `^NSEI`).
- Abnormal return AR_t = R_stock,t - R_NIFTY50,t. CAR[a,b] = sum of AR_t over trading days a to b.
- Reaction (control): CAR[0,+1]. Test windows: CAR[+2,+5] and CAR[+2,+20].

### Voice features (per call, speaker and section)
| Feature | Definition |
|---|---|
| Pitch level (Hz) | median F0 over voiced frames, `librosa.pyin` (60-400 Hz, 16 kHz audio) |
| Pitch variability (semitones) | standard deviation of F0 in semitones over voiced frames |
| Pause share (%) | share of turn time in silences of at least 0.25 s (frames more than 25 dB below the turn's 95th-percentile loudness) |
| Speech rate (words per second) | Whisper words / (turn time - pause time) |
| Loudness variation (dB) | standard deviation of frame loudness over non-pause frames (descriptive only) |
| Jitter (%) | Praat local jitter via parselmouth (descriptive only) |

Each feature is turned into a z-score against the same speaker's own calls in the same section: z = (x - speaker mean) / speaker standard deviation.

**Stress score** (per call and section) = the average, over the call's eligible CEO/MD/CFO speakers, of the average of four z-scores: pitch level, pitch variability, speech rate and pause share. A positive score means a higher and more variable voice, faster speech and more pauses than that person's normal. Pitch level is added to the three measures suggested in the brief because a raised voice is the most often reported vocal sign of stress.

### Text tone
FinBERT (`ProsusAI/finbert`) labels every management sentence (all company speakers, not the moderator or analysts) of the official transcript as positive, negative or neutral. Net tone = (positive - negative) / all sentences, for prepared remarks and Q&A separately. Sentences shorter than 3 words are skipped.

### Tests
- T1 (primary, Q&A): OLS of CAR[+2,+5] and of CAR[+2,+20] on the stress score, the net tone and CAR[0,+1]. Stress and tone are standardised (mean 0, SD 1) in each regression sample, CARs are in %. Standard errors are clustered by day-0 date; 95% confidence intervals use a t distribution with (number of dates - 1) degrees of freedom.
- T2 (secondary): the same with the prepared-remarks measures.
- Holm-adjusted p-values across the 8 coefficients of interest (2 measures x 2 windows x 2 sections).
- T3: Spearman rank correlations with 95% confidence intervals.
- T4: tercile sorts: mean CAR in each third of each measure and the top-minus-bottom difference with a 95% bootstrap confidence interval (2,000 resamples of day-0 dates, seed 42).
- Two pre-declared robustness checks: control for CAR[-1,+1] instead of CAR[0,+1]; CARs winsorised at 1% and 99%.
- Significance level 5%, two-sided.

### Transcription
faster-whisper on the GPU (`compute_type="int8_float16"`, word timestamps, VAD filter, language English). The model is chosen by testing 2 calls for speed and word error rate against the official transcript: the lowest-error model whose projected time fits about 6 hours; between models within 1 point of error, the faster one.

### Implementation details fixed after the pre-registration (all before any return was computed)
The hypotheses, sample rules, definitions and tests above were not changed. These details were left open in the plan and were settled while building the pipeline, before any return was calculated:

- **Test calls and candidate models.** The two model-test calls are the first two recordings downloaded (Adani Energy Solutions and Adani Enterprises, Q2 FY2027). Candidates: `small.en`, `distil-large-v3` and `large-v3-turbo`. `large-v3` was not tested: its 32-layer decoder is several times slower than turbo's 4 layers, so it could not transcribe the sample within 6 hours on this GPU.
- **Pitch settings.** `librosa.pyin` with a 64 ms window, 20 ms hop and a 0.25-semitone pitch grid (librosa's default grid is 0.1 semitone; the coarser grid is faster and adds about 0.07 semitone of rounding noise).
- **Transcripts.** When the NSE filing was a one-page letter with a link, the transcript PDF was taken from the company website (rule 3 allows a transcript posted on the company site). The parser starts at the first speaker turn after the header, reads the management list and titles from the header, and marks the broker who hosts the call as a host, not management. When no moderator announces the Q&A (some calls are run by the company's investor-relations head), the Q&A starts at the first turn announcing questions, else at the first question from an analyst.
- **Start times.** A start time is read only when it carries an explicit marker (a.m./p.m., hrs or IST) and sits within 200 characters after the call date in the recording letter, else in the schedule letter filed in the 30 days before. Bare "12:23" style times were excluded because digital-signature stamps print them.
- **Downloads.** Each file was tried once more after a network error; HTTP 403/404 answers and invalid SSL certificates were treated as final (nothing was bypassed). A download was stopped after 15 minutes.

## Results

<!-- RESULTS-TEXT -->
None of the eight pre-specified coefficients met the Holm-adjusted significance threshold. The Q&A estimates account for the initial share-price reaction.

- For the Q&A voice score, the estimated association over trading days two through five was -0.63 percentage points per standard deviation (95% interval -1.27 to +0.01, 85 calls).
- For the Q&A text tone, the estimated association over trading days two through five was -0.10 percentage points per standard deviation (95% interval -0.66 to +0.45, 85 calls).
- For the Q&A voice score, the estimated association over trading days two through twenty was +0.17 percentage points per standard deviation (95% interval -1.27 to +1.61, 74 calls).
- For the Q&A text tone, the estimated association over trading days two through twenty was -0.92 percentage points per standard deviation (95% interval -2.30 to +0.47, 74 calls).
<!-- END RESULTS-TEXT -->

<!-- TABLES:START -->
**Sample funnel** (`outputs/sample_funnel.csv`; every dropped call and its reason is in `outputs/calls_not_used.csv`)

| Stage | Calls |
|---|---|
| Company-quarters in the design (84 x 6) | 504 |
| With a recording letter about a results call | 368 |
| With a direct, downloadable recording | 171 |
| Recording downloaded | 138 |
| Official transcript parsed into turns | 122 |
| Transcribed and aligned | 129 |
| Alignment coverage at least 50% | 125 |
| With a Q&A stress score | 86 |
| In the primary test (CAR[+2,+5]) | 85 |

**Why calls were not used** (`outputs/calls_not_used.csv`)

| Reason | Company-quarters |
|---|---|
| linked page has no direct media file for this call (or needs a player/login) | 166 |
| no recording letter found in the NSE announcements | 105 |
| aligned (used for tone and other tests where possible) but not in the primary Q&A regression: no Q&A stress score (no CEO/MD/CFO with 30 s in at least 3 calls) or no return data | 37 |
| letter gives no usable recording link | 31 |
| letter is not about a results call | 31 |
| download failed: HTTP 404 | 16 |
| transcript has no speaker turns that could be read (link-only letter, scan or other format) | 14 |
| download failed: SSLError | 6 |
| link returns a web page, not a media file | 4 |
| download failed: ChunkedEncodingError | 4 |
| download failed: HTTP 403 | 2 |
| no transcript filed with NSE within 20 days | 2 |
| download failed: ConnectTimeout | 1 |

**Whisper model test** (`outputs/whisper_model_test.csv`, `outputs/whisper_model_choice.csv`)

| Model | WER on the 2 test calls (%) | Speed (x real time) | Projected time for the sample (h) | Chosen |
|---|---|---|---|---|
| distil-large-v3 | 24.30 | 55.0 | 3.03 |  |
| large-v3-turbo | 22.11 | 48.6 | 3.43 | yes |
| small.en | 24.37 | 81.9 | 2.04 |  |

**T1 and T2: regressions of the post-call abnormal return on stress and tone, controlling for CAR[0,+1]** (`outputs/tests_regressions.csv`; effect = change in CAR in percentage points for a one standard deviation higher measure; standard errors clustered by day-0 date)

| Section | Window | Measure (1 SD) | Effect (pp of CAR) | 95% CI | p | Holm p | Calls | Dates |
|---|---|---|---|---|---|---|---|---|
| Q&A | CAR[+2,+5] | Voice stress | -0.63 | -1.27 to 0.01 | 0.052 | 0.417 | 85 | 62 |
| Q&A | CAR[+2,+5] | Text tone | -0.10 | -0.66 to 0.45 | 0.716 | 1.000 | 85 | 62 |
| Q&A | CAR[+2,+20] | Voice stress | 0.17 | -1.27 to 1.61 | 0.813 | 1.000 | 74 | 55 |
| Q&A | CAR[+2,+20] | Text tone | -0.92 | -2.30 to 0.47 | 0.191 | 1.000 | 74 | 55 |
| Prepared remarks | CAR[+2,+5] | Voice stress | -0.13 | -0.80 to 0.55 | 0.705 | 1.000 | 87 | 63 |
| Prepared remarks | CAR[+2,+5] | Text tone | -0.07 | -0.68 to 0.54 | 0.823 | 1.000 | 87 | 63 |
| Prepared remarks | CAR[+2,+20] | Voice stress | -1.04 | -3.10 to 1.03 | 0.318 | 1.000 | 76 | 56 |
| Prepared remarks | CAR[+2,+20] | Text tone | -0.26 | -1.97 to 1.46 | 0.766 | 1.000 | 76 | 56 |

**T3: Spearman rank correlations** (`outputs/tests_spearman.csv`; CAR[0,+1] rows are descriptive)

| Measure | Window | Calls | Spearman rho | 95% CI | p |
|---|---|---|---|---|---|
| Voice stress, Q&A | CAR[+2,+5] | 85 | -0.17 | -0.37 to 0.04 | 0.113 |
| Voice stress, Q&A | CAR[+2,+20] | 74 | 0.01 | -0.22 to 0.24 | 0.923 |
| Voice stress, Q&A | CAR[0,+1] | 86 | 0.30 | 0.09 to 0.49 | 0.005 |
| Text tone, Q&A | CAR[+2,+5] | 119 | 0.08 | -0.10 to 0.25 | 0.406 |
| Text tone, Q&A | CAR[+2,+20] | 103 | -0.05 | -0.24 to 0.14 | 0.600 |
| Text tone, Q&A | CAR[0,+1] | 120 | 0.16 | -0.02 to 0.33 | 0.085 |
| Voice stress, prepared | CAR[+2,+5] | 87 | -0.07 | -0.27 to 0.14 | 0.531 |
| Voice stress, prepared | CAR[+2,+20] | 76 | -0.15 | -0.37 to 0.08 | 0.187 |
| Voice stress, prepared | CAR[0,+1] | 88 | -0.01 | -0.22 to 0.20 | 0.915 |
| Text tone, prepared | CAR[+2,+5] | 123 | 0.02 | -0.16 to 0.19 | 0.864 |
| Text tone, prepared | CAR[+2,+20] | 106 | -0.00 | -0.19 to 0.19 | 0.967 |
| Text tone, prepared | CAR[0,+1] | 124 | -0.02 | -0.20 to 0.16 | 0.813 |

**T4: mean CAR by third of each measure** (`outputs/tests_terciles.csv`; CI from 2,000 resamples of day-0 dates)

| Measure | Window | Calls | Low third (%) | Middle third (%) | High third (%) | High minus low (pp) | 95% bootstrap CI |
|---|---|---|---|---|---|---|---|
| Voice stress, Q&A | CAR[+2,+5] | 85 | 0.30 | -0.02 | -0.42 | -0.72 | -2.37 to 1.02 |
| Voice stress, Q&A | CAR[+2,+20] | 74 | 0.68 | -0.51 | -0.31 | -1.00 | -3.93 to 2.37 |
| Text tone, Q&A | CAR[+2,+5] | 119 | -1.01 | 0.64 | -0.30 | 0.71 | -0.48 to 1.92 |
| Text tone, Q&A | CAR[+2,+20] | 103 | 0.39 | 1.08 | -0.78 | -1.17 | -4.16 to 1.68 |
| Voice stress, prepared | CAR[+2,+5] | 87 | 0.08 | -0.04 | -0.07 | -0.15 | -2.05 to 1.60 |
| Voice stress, prepared | CAR[+2,+20] | 76 | 1.71 | -0.32 | -1.26 | -2.97 | -6.69 to 0.52 |
| Text tone, prepared | CAR[+2,+5] | 123 | -0.34 | -0.29 | -0.19 | 0.14 | -1.25 to 1.43 |
| Text tone, prepared | CAR[+2,+20] | 106 | 0.92 | -0.31 | -0.15 | -1.08 | -4.36 to 2.00 |

**Robustness (pre-declared)** (`outputs/tests_regressions.csv`)

| Specification | Section | Window | Measure | Effect (pp) | 95% CI | p | Calls |
|---|---|---|---|---|---|---|---|
| Control CAR[-1,+1] | Q&A | CAR[+2,+5] | Voice stress | -0.52 | -1.10 to 0.06 | 0.076 | 85 |
| Control CAR[-1,+1] | Q&A | CAR[+2,+5] | Text tone | -0.05 | -0.59 to 0.48 | 0.843 | 85 |
| CARs winsorised 1%/99% | Q&A | CAR[+2,+5] | Voice stress | -0.66 | -1.29 to -0.03 | 0.041 | 85 |
| CARs winsorised 1%/99% | Q&A | CAR[+2,+5] | Text tone | -0.09 | -0.65 to 0.46 | 0.735 | 85 |
| Control CAR[-1,+1] | Q&A | CAR[+2,+20] | Voice stress | 0.34 | -1.02 to 1.69 | 0.621 | 74 |
| Control CAR[-1,+1] | Q&A | CAR[+2,+20] | Text tone | -0.83 | -2.22 to 0.56 | 0.236 | 74 |
| CARs winsorised 1%/99% | Q&A | CAR[+2,+20] | Voice stress | 0.17 | -1.26 to 1.60 | 0.814 | 74 |
| CARs winsorised 1%/99% | Q&A | CAR[+2,+20] | Text tone | -0.91 | -2.29 to 0.47 | 0.193 | 74 |
| Control CAR[-1,+1] | Prepared remarks | CAR[+2,+5] | Voice stress | -0.13 | -0.80 to 0.54 | 0.699 | 87 |
| Control CAR[-1,+1] | Prepared remarks | CAR[+2,+5] | Text tone | -0.08 | -0.69 to 0.53 | 0.796 | 87 |
| CARs winsorised 1%/99% | Prepared remarks | CAR[+2,+5] | Voice stress | -0.14 | -0.81 to 0.53 | 0.684 | 87 |
| CARs winsorised 1%/99% | Prepared remarks | CAR[+2,+5] | Text tone | -0.05 | -0.65 to 0.55 | 0.861 | 87 |
| Control CAR[-1,+1] | Prepared remarks | CAR[+2,+20] | Voice stress | -1.06 | -3.11 to 0.98 | 0.302 | 76 |
| Control CAR[-1,+1] | Prepared remarks | CAR[+2,+20] | Text tone | -0.30 | -2.06 to 1.46 | 0.735 | 76 |
| CARs winsorised 1%/99% | Prepared remarks | CAR[+2,+20] | Voice stress | -1.10 | -3.05 to 0.85 | 0.263 | 76 |
| CARs winsorised 1%/99% | Prepared remarks | CAR[+2,+20] | Text tone | -0.19 | -1.83 to 1.45 | 0.815 | 76 |

**Validation checks** (`outputs/validation_checks.csv`)

| Check | Expected | Actual | Result |
|---|---|---|---|
| Whisper model chosen by the pre-registered rule (lowest WER that fits 6 h) | large-v3-turbo | large-v3-turbo | PASS |
| WER of the chosen model on the 2 test calls (vs edited official transcript) | below 30% on each call | 18.4%; 25.8% | PASS |
| Total transcription time within the budget | <= 6 h | 3.62 h | PASS |
| Whisper language detection | English on every call (probability > 0.9) | min 1.000 | PASS |
| Alignment coverage of calls kept (rule S5) | >= 50% on every kept call | min 51.0%, median 90.0% | PASS |
| Every call in the sample passed alignment | all sample calls in the S5 pass list | 125 of 125 | PASS |
| Every downloaded recording has a SHA-256 checksum and a duration of at least 5 minutes | all ok rows | 138 of 138 with checksum, min 29.6 min | PASS |
| Pitch level in the human range | all median F0 within 60-400 Hz, 1st-99th pct within 75-300 Hz | 84-227 Hz (p1 97, p99 205) | PASS |
| Speech rate in the human range | 1.5-4.5 words per second for 98% of speaker-sections | p1 1.55, median 2.77, p99 3.69 | PASS |
| Pause share between 0 and 0.6 | all values in [0, 0.6] | 0.004-0.366 | PASS |
| FinBERT labels the 10 hand-written sentences as expected | 10 of 10 | 10 of 10 | PASS |
| Call date from the exchange letter is printed on the transcript | >= 90% of sample calls | 97.6% (122 of 125) | PASS |
| Day 0 is never before the call (and after the call date when the call ended after 15:30 or time unknown) | 0 violations | 0 | PASS |
| No test window starts on or before the call date | 0 violations | 0 | PASS |
| Every CAR[+2,+20] window ends by the last close (20-Nov-2026, rule S7) | 0 windows after 20-Nov-2026 | 0 | PASS |
| Holm-adjusted p-values are not below the raw p-values | p_holm >= p for the 8 coefficients | 8 | PASS |
| Regression sample sizes are positive and clusters <= calls | n >= clusters >= 10 | n 74-87, clusters 55-63 | PASS |
| Own cluster-robust OLS matches statsmodels (primary Q&A regression, CAR[+2,+5]) | same coefficients and standard errors (difference < 1e-8) | max difference 5.6e-16 | PASS |
| No published file above 20 MB | max <= 20 MB | 2.48 MB | PASS |
| Published folder size | <= 60 MB | 19.1 MB in 711 files | PASS |
<!-- TABLES:END -->

![Sample funnel](figures/fig1_sample_funnel.png)

![Who speaks when in one call](figures/fig2_alignment_timeline.png)

![Voice features](figures/fig6_voice_features.png)

![Stress and tone against later returns](figures/fig3_measures_vs_car.png)

![Regression coefficients](figures/fig4_coefficients.png)

![Tercile sorts](figures/fig5_terciles.png)

## Key takeaways

<!-- TAKEAWAYS -->
None of the eight pre-specified coefficients met the Holm-adjusted significance threshold. Read the sample funnel alongside the estimates. The recording and alignment requirements limit which calls contribute to the results.
<!-- END TAKEAWAYS -->

## Limitations

- **Small sample and many tests.** About a hundred calls, clustered on a few dozen dates in each results season, give wide confidence intervals; eight coefficients are tested, so a single p-value below 5% would be weak evidence even before the Holm correction.
- **Selection.** Only companies that post direct audio files enter the sample (many large companies use YouTube or web players, which were excluded on purpose). Companies are today's index members, so firms that dropped out of the indices are missing (survivorship).
- **Voice measures are noisy.** Phone-line audio, background noise, interpreters and several people answering one question all move pitch and pause measures. Each speaker's normal is estimated from only 3 to 6 calls. The stress score is a simple average with equal weights, not a validated psychological scale.
- **Alignment and transcripts.** Official transcripts are edited (filler words removed, grammar fixed), so word error rates overstate Whisper's real errors and some turns cannot be timed. Speaker titles come from the transcript header; a CEO whose title is printed differently can be missed.
- **FinBERT** was trained on English financial news and analyst reports, not Indian call transcripts; polite phrases ("thank you for the question") are mostly neutral but can be scored positive.
- **Benchmark.** Abnormal returns subtract the NIFTY 50 return (a market-adjusted model with beta 1); a stock with a high beta will show market moves as abnormal returns. Day 0 for calls with an unknown start time is set one day later by rule, which is safe against look-ahead but can move part of the reaction into the control window.
- **Model training data.** Whisper and FinBERT were trained on data that may include some of these companies' public material; this does not create look-ahead in the returns but means the tools are not independent of the text.

## How to reproduce

```
python -m pip install -r requirements.txt
python src/run_all.py
python -m jupyter nbconvert --to notebook --execute --inplace earnings_call_stress.ipynb --ExecutePreprocessor.timeout=1800
```

`python src/run_all.py` rebuilds every file in `outputs/` and `figures/` from the published files in `data/` in a few minutes, runs the validation checks and the document number check. The whole pipeline, including the downloads and the GPU transcription (several hours, needs ffmpeg and an NVIDIA GPU), is `python src/run_all.py --full`; it fetches the recordings again from the URLs in `data/recordings_manifest.csv`. Every step skips work already on disk.

## Tools: the post's stack vs what I used, and why

| Post's tool | What I used | Why |
|---|---|---|
| Python | Python 3.14 | Same |
| Whisper | faster-whisper 1.2.1 running Whisper `large-v3-turbo` on the GPU (int8_float16) | The same Whisper model, run by the CTranslate2 engine, which is several times faster and fits a 4 GB GPU |
| librosa | librosa 0.11 (`pyin`, RMS loudness), plus praat-parselmouth for jitter | Same; Praat is the standard tool for jitter |
| FinBERT | `ProsusAI/finbert` through transformers 5.24, on the CPU | Same |
| yfinance | yfinance 1.7.0 | Same |
| (not in the post) | Official transcripts, aligned to Whisper's words with rapidfuzz | Whisper cannot tell speakers apart; the transcript names who speaks each turn |
| (not in the post) | NSE announcements API and PyMuPDF | To find each call's recording link, date and start time in the exchange letters |

Educational project, not investment advice.
