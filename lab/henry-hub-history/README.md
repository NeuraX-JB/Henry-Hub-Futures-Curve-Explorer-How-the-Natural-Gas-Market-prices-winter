# Henry Hub History

**[Open the interactive archive](https://neurax-jb.github.io/Henry-Hub-Futures-Curve-Explorer-How-the-Natural-Gas-Market-prices-winter/lab/henry-hub-history/)** · [Research Lab](https://neurax-jb.github.io/Henry-Hub-Futures-Curve-Explorer-How-the-Natural-Gas-Market-prices-winter/lab/) · [John Barreto’s GitHub profile](https://github.com/NeuraX-JB)

Browse daily highs and lows for U.S. natural gas futures, one week at a time. This snapshot covers **1,916 weeks** and **9,222 sessions** through **18 December 2026**.

## Use it offline

Download [index.html](https://raw.githubusercontent.com/NeuraX-JB/Henry-Hub-Futures-Curve-Explorer-How-the-Natural-Gas-Market-prices-winter/main/lab/henry-hub-history/index.html) and open the saved copy in a modern browser with JavaScript enabled. The file includes the full archive. Only the links to the original sources need an internet connection. No account, Excel installation, build step or API key is needed to use a local copy.

On a phone, use **Open with** and choose a browser if the file manager shows a text preview.

## Week of 14 December 2026

| Session | High | Low | Range |
|---|---:|---:|---:|
| Mon 14 | 3.980 | 3.800 | 0.180 |
| Tue 15 | 3.958 | 3.808 | 0.150 |
| Wed 16 | **4.032** | 3.866 | 0.166 |
| Thu 17 | 3.993 | 3.585 | 0.408 |
| Fri 18 | 3.653 | **3.523** | 0.130 |
| **Week 51** | **4.032** | **3.523** | **0.509** |

Select Thursday in the viewer to compare the 55 Bcf withdrawal with the 43 Bcf forecast and read the market report for that session.

## Explore the history

- **Week** shows five trading days. Choose a year and a Monday, then tap a day for its market note, price feed, weather and storage details. Arrows step through adjacent weeks.
- **Year** lists the annual high, low and widest session. A date opens that trading week. Expand a month to compare weekly ranges.
- **Storage** compares the published change with the forecast and shows the stock level for the selected Friday. These figures refer to different reporting periods.
- **Guide** explains the price feeds, missing values, contract changes and evidence labels.

## Reading the numbers

Prices are in U.S. dollars per million British thermal units. The calendar begins on 3 April 1990. The first verified range is 4 April. A dash marks an unavailable range. The first and last years are partial.

The archive uses historical futures series from Investing.com and Yahoo Finance. Delivery months change as contracts expire. A weekly range can include two contracts, and providers can switch on different dates. The daily notes flag discrepancies. EIA storage and NOAA weather data provide additional context.

There are 1,690 sessions with a day report or press summary. Other notes describe data or conditions around that session. Treat these as context. Even a dated report rarely explains both exact price extremes.

## Project details

The viewer runs entirely from `index.html`. It expands an embedded gzip snapshot with the browser's `DecompressionStream` API. It makes no automatic network requests and contains no live update service. The **Guide** and daily notes include the source references.

Run the optional offline data checks with Python 3.10 or later from this directory.

```sh
python3 verify.py index.html
```

To compare all six sets of values and external source links with the original workbook, also provide its local path.

```sh
python3 verify.py index.html /path/to/Henry-Hub-Weekly-Ranges-1990-2026.xlsx
```

The archive includes third-party data. This project grants no license to redistribute that data. Check each provider’s terms before reusing it.
