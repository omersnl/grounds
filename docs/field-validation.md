# Compare a forecast with a real game

No real game has been measured yet. These steps keep the comparison fair by saving the forecast first.

1. Before tipoff, choose **I'm UVA staff**, set the game conditions and download the forecast from **Budget and attendance scenarios**. Keep the original file.
2. Make a blank observation sheet from the repository root:

   ```bash
   python pipeline/validate_forecast.py forecast.json > observations.csv
   ```

3. Fill in what was observed and where it came from: date, observer, method and sample size. Leave unknowns blank, and use one row per metric and location.

   | Metric | Measurement |
   |---|---|
   | `fill_minute` | When a lot reaches 97% full, in minutes since midnight. Enter `never` only if someone watched it throughout. |
   | `walk_minutes` | Walking time from the lot to the arena without crowds |
   | `wait_minutes` | Average wait for the named shuttle after the game |
   | `clear_minutes` | Minutes from the end of the event until 95% of departing cars are gone |

4. Compare:

   ```bash
   python pipeline/validate_forecast.py forecast.json observations.csv > comparison.csv
   ```

The report lists false alarms and missed fills separately from errors in the numbers. If you use some games to tune the model, check it on different ones.
