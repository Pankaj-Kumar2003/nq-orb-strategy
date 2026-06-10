import pandas as pd
import numpy as np
import pytz
import yfinance as yf

# ==========================================
# 1. DOWNLOAD DATA & CONFIGURATION
# ==========================================
print("Fetching NQ data (last 60 days available)...")
df = yf.download("NQ=F", period="60d", interval="5m")
df.columns = [col[0] if isinstance(col, tuple) else col for col in df.columns]
df = df.reset_index()

# Handle Timezones (Force America/New_York)
df['Datetime'] = pd.to_datetime(df['Datetime']).dt.tz_convert('America/New_York')
df['Date'] = df['Datetime'].dt.date
df['TimeNum'] = df['Datetime'].dt.hour * 100 + df['Datetime'].dt.minute

# Calculate Daily 200 EMA (Using daily bars simulation)
# To match your request.security logic simply:
daily_df = yf.download("NQ=F", period="2y", interval="1d")
daily_df.columns = [col[0] if isinstance(col, tuple) else col for col in daily_df.columns]
daily_df['Daily_200EMA'] = daily_df['Close'].ewm(span=200, adjust=False).mean()
daily_trend = daily_df[['Daily_200EMA']].reset_index()
daily_trend['Date'] = pd.to_datetime(daily_trend['Date']).dt.date

# Merge Daily Trend back into Intraday Data
df = pd.merge(df, daily_trend, on='Date', how='left')

# Frictions & Parameters
SLIPPAGE = 2.0          # 2 points of slippage
COMMISSION = 2.50       # Cash per contract
RISK_REWARD = 1.0       # 1:1 risk reward ratio
USE_HALFWAY_STOP = True # Stop loss at 50% of the range
USE_PULLBACK_LIMIT = True # True = Entry at range edge, False = Entry at bar close

# ==========================================
# 2. CORE BACKTESTING LOOP
# ==========================================
results = []
grouped = df.groupby('Date')

for date, day_data in grouped:
    # A. Filter Session Times
    range_session = day_data[(day_data['TimeNum'] >= 930) & (day_data['TimeNum'] <= 945)]
    trade_session = day_data[(day_data['TimeNum'] > 945) & (day_data['TimeNum'] <= 1130)]
    
    if range_session.empty or trade_session.empty:
        continue
        
    # B. Capture Range Boundaries
    range_high = range_session['High'].max()
    range_low = range_session['Low'].min()
    range_size = range_high - range_low
    
    # C. Resolve Daily Trend Filter
    # Check if close of day before was above daily 200 EMA
    day_ema = day_data['Daily_200EMA'].iloc[0]
    day_start_close = day_data['Close'].iloc[0]
    daily_bullish = day_start_close > day_ema if not pd.isna(day_ema) else True

    # State variables for the active day
    position = None # "LONG", "SHORT", or None
    entry_price = 0
    active_sl = 0
    active_tp = 0
    reached_be = False
    traded_today = False

    # D. Scan the Trading Session Bar-by-Bar
    for idx, bar in trade_session.iterrows():
        current_time = bar['TimeNum']
        
        # 1. HANDLE HARD TIME CUTOFF (11:30 AM)
        if current_time >= 1130 and position is not None:
            exit_price = bar['Close']
            pnl = (exit_price - entry_price) if position == "LONG" else (entry_price - exit_price)
            # Subtract frictions
            pnl_points = pnl - SLIPPAGE - (COMMISSION / 20.0) # NQ point value conversion check
            results.append({"Date": date, "Type": position, "Entry": entry_price, "Exit": exit_price, "Outcome": "Time Cutoff", "Points": pnl_points})
            position = None
            break

        # 2. LOOK FOR BREAKOUTS IF NOT IN A TRADE
        if position is None and not traded_today:
            # Bullish Breakout
            if bar['High'] > range_high and daily_bullish:
                entry_price = range_high if USE_PULLBACK_LIMIT else bar['Close']
                # Apply slippage immediately on entry
                entry_price += SLIPPAGE 
                
                stop_distance = (range_size * 0.5) if USE_HALFWAY_STOP else range_size
                active_sl = entry_price - stop_distance
                active_tp = entry_price + (stop_distance * RISK_REWARD)
                
                position = "LONG"
                traded_today = True
                initial_risk = entry_price - active_sl
                continue
                
            # Bearish Breakout
            elif bar['Low'] < range_low and not daily_bullish:
                entry_price = range_low if USE_PULLBACK_LIMIT else bar['Close']
                entry_price -= SLIPPAGE
                
                stop_distance = (range_size * 0.5) if USE_HALFWAY_STOP else range_size
                active_sl = entry_price + stop_distance
                active_tp = entry_price - (stop_distance * RISK_REWARD)
                
                position = "SHORT"
                traded_today = True
                initial_risk = active_sl - entry_price
                continue

        # 3. MANAGE THE ACTIVE TRADE
        if position == "LONG":
            # Check Break-Even Trigger (AutoBE)
            if not reached_be and bar['High'] >= (entry_price + initial_risk):
                active_sl = entry_price
                reached_be = True
                
            # Check Stop Loss
            if bar['Low'] <= active_sl:
                pnl_points = (active_sl - entry_price) - SLIPPAGE - (COMMISSION / 20.0)
                results.append({"Date": date, "Type": "LONG", "Entry": entry_price, "Exit": active_sl, "Outcome": "LOSS" if not reached_be else "BE", "Points": pnl_points})
                position = None
                break
            # Check Take Profit
            elif bar['High'] >= active_tp:
                pnl_points = (active_tp - entry_price) - SLIPPAGE - (COMMISSION / 20.0)
                results.append({"Date": date, "Type": "LONG", "Entry": entry_price, "Exit": active_tp, "Outcome": "WIN", "Points": pnl_points})
                position = None
                break

        elif position == "SHORT":
            # Check Break-Even Trigger (AutoBE)
            if not reached_be and bar['Low'] <= (entry_price - initial_risk):
                active_sl = entry_price
                reached_be = True
                
            # Check Stop Loss
            if bar['High'] >= active_sl:
                pnl_points = (entry_price - active_sl) - SLIPPAGE - (COMMISSION / 20.0)
                results.append({"Date": date, "Type": "SHORT", "Entry": entry_price, "Exit": active_sl, "Outcome": "LOSS" if not reached_be else "BE", "Points": pnl_points})
                position = None
                break
            # Check Take Profit
            elif bar['Low'] <= active_tp:
                pnl_points = (entry_price - active_tp) - SLIPPAGE - (COMMISSION / 20.0)
                results.append({"Date": date, "Type": "SHORT", "Entry": entry_price, "Exit": active_tp, "Outcome": "WIN", "Points": pnl_points})
                position = None
                break

# ==========================================
# 3. PERFORMANCE METRICS REPORT
# ==========================================
results_df = pd.DataFrame(results)

if not results_df.empty:
    total_trades = len(results_df)
    wins = len(results_df[results_df['Outcome'] == 'WIN'])
    losses = len(results_df[results_df['Outcome'] == 'LOSS'])
    breakevens = len(results_df[results_df['Outcome'] == 'BE'])
    cutoffs = len(results_df[results_df['Outcome'] == 'Time Cutoff'])
    
    win_rate = (wins / total_trades) * 100
    total_points = results_df['Points'].sum()
    
    print("\n==============================================")
    print("📈 NQ OPENING RANGE BREAKOUT PYTHON RESULTS 📈")
    print("==============================================")
    print(f"First Trade Date:     {results_df.iloc[0]['Date']}")
    print(f"Total Trades Logged:  {total_trades}")
    print(f"Wins (TP Hit):        {wins}")
    print(f"Losses (SL Hit):      {losses}")
    print(f"Breakevens (AutoBE):  {breakevens}")
    print(f"Time Cutoffs (11:30): {cutoffs}")
    print(f"Calculated Win Rate:  {win_rate:.2f}%")
    print(f"Net Strategy Points:  {total_points:.2f} NQ Points")
    print("==============================================")
else:
    print("\nNo trades met all criteria (Session, Vol, and Trend filters).")