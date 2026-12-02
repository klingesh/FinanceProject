# From one transfer to a suspected ring

Imagine a detector flags payments connecting accounts A to B and B to C. The shared account B links the alerts into one group. A label supplied by the simulator tells us which payments belonged to an actual simulated attempt. During evaluation we can compare those labels with what the detector found.

Start with the held-out period in the split summary. Divide 1,611 by 863,900 to see that only about 0.19% of transfers carry a laundering label. Then read the precision and recall columns together. High recall can be expensive if it creates many false alerts.

For a worked account example, suppose the true attempt contains A, B and D, while the flagged group contains A, B and C. The intersection contains two accounts and the union four. The Jaccard overlap is one half. It measures how specifically a detector recovers the accounts. Ring recall uses the share of labelled transfers flagged and answers a different question.

In a threshold choice, compare the validation results first. Evaluate that same threshold on the later period. Looking at test labels to pick the best threshold would overstate performance. Compare the number of transfers an analyst could review with precision at a fixed alert budget.

The labelled attempts come from the simulated pattern file. Some labelled laundering transfers have no listed attempt. They still count when scoring individual transfers.
