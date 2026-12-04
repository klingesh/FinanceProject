# Project 15 explained simply: does a nervous-sounding boss on the results call predict the share price?

## What this project does

The study asks whether the sound of a management answer adds information about later stock returns after accounting for the initial market reaction. The word stress here names an acoustic score. Microphones, line quality and speaking style can all affect it.

## Why this data, and why not the obvious alternatives

**Why Indian companies.** Since SEBI changed its listing rules, every listed company in India must put the audio recording of its results call on its website by the next trading day, and the transcript within five working days, and must tell the exchanges where to find them (Regulation 46(2)(oa) of SEBI's listing rules, quoted in `data/sebi_lodr_reg46_2_oa.txt`). So for India there is an official, free source of both the voice and the words for every call. Most US companies keep their webcasts behind registration pages, and their transcripts are sold by data vendors.

**Why the NIFTY 50 and NIFTY Next 50.** They are the 100 largest and most traded Indian companies, so their prices react quickly and reliably. The 22 companies already used in Projects 1-10 were left out so this project adds new companies to the portfolio. That leaves 84.

**Why not YouTube.** Many companies stream their call on YouTube. YouTube's terms forbid downloading, so those calls were recorded as "not usable" and skipped. Only direct audio files on the companies' own websites were downloaded, and only without any login or player trick.

**Why the official transcript as well as Whisper.** Whisper (the speech-to-text model) writes down what was said and when, but it cannot tell who is speaking. The official transcript names the speaker of every turn but has no times. Lining the two up word by word gives each stretch of audio a speaker. That is how the voice of the CEO and CFO can be measured separately from the analysts.

## How I did it, step by step

```mermaid
flowchart LR
    A["NSE announcements<br/>(84 companies)"] -->|find_calls.py| B["recording letters<br/>and call dates"]
    B -->|recordings.py| C["audio files<br/>(local only)"]
    B -->|transcripts.py| D["official transcripts<br/>-> speaker turns"]
    C -->|transcribe.py, GPU| E["Whisper words<br/>with times"]
    D --> F["align_calls.py<br/>who speaks when"]
    E --> F
    F -->|voice_calls.py| G["pitch, pauses,<br/>speech rate"]
    D -->|tone.py, FinBERT| H["net tone"]
    G -->|stress.py| I["stress score"]
    I --> J["stat_tests.py<br/>vs abnormal returns"]
    H --> J
    K["Yahoo prices"] -->|build_events.py| J
```

1. Match each exchange announcement to a recording and official transcript. Use the call time to choose the first trading day when investors could react.
2. Match the timed words from the recording to the official speaker turns. Keep management's prepared remarks and answers to analysts separate.
3. Measure pitch, variation, speech rate and pauses. Compare each speaker with their own other calls, then average the standardised components according to the pre-specified rule.
4. Score the words separately using FinBERT. To measure the market reaction, subtract the NIFTY return from the stock return on each trading day and sum over the window.
5. Estimate the association between these measures and later abnormal returns, controlling for the initial reaction. Read the uncertainty interval and multiple-testing adjustment alongside the estimate.

## Where every important number came from

The [sample funnel](../outputs/) accounts for observations lost at each stage. The [regression table](../outputs/tests_regressions.csv) supplies the Q&A and prepared-remarks coefficients. The [tercile table](../outputs/tests_terciles.csv) compares calls in the high and low thirds. A coefficient is in percentage points of abnormal return for a standardised change in the measure.

## Key assumptions and why

| Assumption | Why |
|---|---|
| Abnormal return = stock return minus NIFTY 50 return | Simple and standard for short windows; it removes the market's move on the same day. It ignores that some stocks move more than the market (beta) |
| Day 0 = call date if the call started before 15:30, else the next trading day; unknown start time = next trading day | Prices can only react after people hear the call. Treating unknown times as "after the close" means no test window can start before the call |
| The reaction CAR[0,+1] is a control | The results themselves move the price on day 0 and day 1. The question is whether the voice or the tone predicts what happens after that |
| Each person is compared with their own average (z-score), across at least 3 calls | Voices differ: a deep voice is not a calm voice. Only changes from the same person's normal can mean stress |
| Stress score = average of four z-scores (pitch level, pitch variability, speech rate, pause share), equal weights | Fixed in advance and simple; no weights were fitted to the returns, so the test cannot be overfitted |
| Calls with less than 50% of the transcript words matched to the audio are dropped | Below that the speaker times are unreliable |
| A speaker needs at least 30 seconds of speech in a section | Pitch and pause measures from a few seconds are mostly noise |
| Standard errors clustered by day-0 date | Many companies report on the same days, and their returns share that day's news; clustering stops the test from treating them as independent |

## Words you need to know

| Term | Meaning |
|---|---|
| Earnings call (results call) | A conference call where management presents the quarter's results and answers analysts' questions |
| Prepared remarks / Q&A | The scripted opening speech, then the unscripted question-and-answer part |
| Whisper / faster-whisper | OpenAI's speech-to-text model; faster-whisper runs the same model with a faster engine |
| Word error rate (WER) | Share of words Whisper got wrong (substituted, missed or added) compared with a reference text |
| Alignment coverage | Share of the official transcript's words that could be matched to a Whisper word with a time |
| Pitch (F0) | How high or low a voice sounds, measured in hertz (vibrations per second) |
| Semitone | A step on the musical scale; 12 semitones double the pitch. Used because it measures pitch changes the way the ear hears them |
| Pause share | The share of a person's speaking time that is silence of at least a quarter of a second |
| z-score | How many standard deviations a value is above (or below) that person's own average |
| FinBERT | A language model trained on financial text that labels a sentence positive, negative or neutral |
| Net tone | (positive sentences - negative sentences) / all sentences |
| Abnormal return (AR), CAR | The stock's return minus the NIFTY 50 return; CAR adds them up over a window of days |
| Clustered standard errors | Error bars that allow returns on the same day to be related |
| Holm correction | A way to adjust p-values when several tests are run, so that one lucky result is not taken as proof |
| Pre-registration | Writing down the hypotheses, rules and tests before looking at the results |

## How to check the work yourself

1. Run `python src/run_all.py`. It rebuilds every file in `outputs/` and `figures/` from `data/` and prints the PASS/FAIL table (`outputs/validation_checks.csv`).
2. Open `outputs/calls_not_used.csv`: every company-quarter that is not in the tests is listed with the reason.
3. Pick a call in `data/recordings_manifest.csv`, open its URL and listen to the first minute; compare with `data/turns/<call_id>.csv` (the official text) and `data/aligned_turns/<call_id>.csv` (the times found by the alignment).
4. Check a return: take `source_data/yahoo_finance/<SYMBOL>.NS.csv` and `IDX_NSEI.csv` (the NIFTY 50), compute the daily returns around a call's `day0` in `data/events.csv`, and add the differences over days +2 to +5.
5. `outputs/doc_number_check.csv` shows that every number in the two READMEs appears in `outputs/`.

## How to explain this project in an interview

**Why measure Q&A separately?** Executives can rehearse prepared remarks. Unscripted answers may carry different information.

**Why compare each person with themselves?** Natural pitch and speaking speed differ across people. Within-speaker comparisons reduce that source of variation.

**What would change your interpretation?** A small p-value from one window is less persuasive if it disappears after the multiple-test adjustment. Compare the directions and intervals across windows and check how many calls survived alignment.
