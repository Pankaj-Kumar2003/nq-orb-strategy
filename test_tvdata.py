import pandas as pd
import requests

# Alternative: Use AlphaVantage or Direct API Approach
# Since tvdatafeed is not available, we can use yfinance with better parameters

import yfinance as yf

print("Attempting to fetch NQ futures data with detailed parameters...")

# Try fetching with specific parameters
try:
    # Use NQ (Micro Nasdaq 100 Futures) or NQ=F (Direct)
    df = yf.download("NQ=F", period="60d", interval="5m", prepost=False)
    
    if df.empty:
        print("❌ No data returned from Yahoo Finance")
    else:
        df = df.reset_index()
        df.rename(columns={'Datetime': 'Datetime', 'Open': 'Open', 'High': 'High', 'Low': 'Low', 'Close': 'Close'}, inplace=True)
        
        # Format for your backtester
        df['Date'] = df['Datetime'].dt.date
        df['TimeNum'] = df['Datetime'].dt.hour * 100 + df['Datetime'].dt.minute
        
        print("\n✅ Data Fetched Successfully!")
        print(f"Rows: {len(df)}")
        print(df.head(10))
        print("\n" + "="*50)
        print(df.tail(10))
        
except Exception as e:
    print(f"❌ Error fetching data: {e}")
    print("\nNote: tvdatafeed is not officially available via pip")
    print("Alternative options:")
    print("1. Install from GitHub: pip install git+https://github.com/spartan737/Tv_DataFeed")
    print("2. Use yfinance (current setup)")
    print("3. Use IB API / Direct broker API")
