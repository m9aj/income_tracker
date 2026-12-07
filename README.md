# Income & Tax Withholding Tracker

Combines a live pay-stub & interest tax withholding estimator (Self + Spouse, Standard Deduction, Federal + California + Additional Medicare Tax) with a multi-year net salary history tracker (pre-imported from `Sound Pay Summary.ods`).

## Deployment
```bash
cd ~/Projects/server && ./install income-tracker
```
Data is persisted at `/mnt/containers/data/income-tracker/income.db`.
