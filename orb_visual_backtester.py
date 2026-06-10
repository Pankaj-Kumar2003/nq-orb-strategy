import pandas as pd
import numpy as np
import yfinance as yf
import quantstats as qs
from datetime import datetime

print("="*70)
print("🎯 NQ OPENING RANGE BREAKOUT - VISUAL BACKTESTER WITH QUANTSTATS")
print("="*70)

# ==========================================
# 1. FETCH DEEP INTRADAY DATA (60 Days of 5-Minute Bars)
# ==========================================
print("\n📊 Downloading 5-minute NQ data...")
df = yf.download("NQ=F", period="60d", interval="5m")
df.columns = [col[0] if isinstance(col, tuple) else col for col in df.columns]
df = df.reset_index()

df['Datetime'] = pd.to_datetime(df['Datetime']).dt.tz_convert('America/New_York')
df['Date'] = df['Datetime'].dt.date
df['TimeNum'] = df['Datetime'].dt.hour * 100 + df['Datetime'].dt.minute

print(f"✅ Data fetched: {len(df)} bars from {df['Date'].min()} to {df['Date'].max()}")

# Download daily data for 200 EMA
daily_df = yf.download("NQ=F", period="2y", interval="1d")
daily_df.columns = [col[0] if isinstance(col, tuple) else col for col in daily_df.columns]
daily_df['Daily_200EMA'] = daily_df['Close'].ewm(span=200, adjust=False).mean()
daily_trend = daily_df[['Daily_200EMA']].reset_index()
daily_trend['Date'] = pd.to_datetime(daily_trend['Date']).dt.date

df = pd.merge(df, daily_trend, on='Date', how='left')

# ==========================================
# 2. STRATEGY PARAMETERS
# ==========================================
SLIPPAGE = 2.0              # 2 points slippage
COMMISSION = 2.50           # $2.50 per contract
RISK_REWARD = 1.0           # 1:1 risk/reward
USE_HALFWAY_STOP = True     # Stop at 50% of range
USE_PULLBACK_LIMIT = True   # Entry at range edge
STARTING_CAPITAL = 25500    # $25,500 starting balance
POINT_VALUE = 20            # $20 per NQ point

# Track daily returns for QuantStats
daily_returns_list = []
equity_curve = [STARTING_CAPITAL]
current_equity = STARTING_CAPITAL

# ==========================================
# 3. RUN BACKTEST LOGIC
# ==========================================
results = []
grouped = df.groupby('Date')

for date, day_data in grouped:
    # Filter sessions
    range_session = day_data[(day_data['TimeNum'] >= 930) & (day_data['TimeNum'] <= 945)]
    trade_session = day_data[(day_data['TimeNum'] > 945) & (day_data['TimeNum'] <= 1130)]
    
    if range_session.empty or trade_session.empty:
        continue
    
    # Capture range boundaries
    range_high = range_session['High'].max()
    range_low = range_session['Low'].min()
    range_size = range_high - range_low
    
    # Daily trend filter
    day_ema = day_data['Daily_200EMA'].iloc[0]
    day_start_close = day_data['Close'].iloc[0]
    daily_bullish = day_start_close > day_ema if not pd.isna(day_ema) else True
    
    # Initialize daily PnL
    day_pnl = 0
    position = None
    entry_price = 0
    active_sl = 0
    active_tp = 0
    reached_be = False
    traded_today = False
    initial_risk = 0
    
    # Scan trading session bar-by-bar
    for idx, bar in trade_session.iterrows():
        current_time = bar['TimeNum']
        
        # Hard time cutoff at 11:30
        if current_time >= 1130 and position is not None:
            exit_price = bar['Close']
            pnl_points = (exit_price - entry_price) if position == "LONG" else (entry_price - exit_price)
            pnl_points = pnl_points - SLIPPAGE - (COMMISSION / POINT_VALUE)
            day_pnl += pnl_points * POINT_VALUE
            results.append({
                "Date": date, 
                "Type": position, 
                "Entry": entry_price, 
                "Exit": exit_price, 
                "Outcome": "Time Cutoff", 
                "Points": pnl_points
            })
            position = None
            break
        
        # Look for entries
        if position is None and not traded_today:
            # Bullish breakout
            if bar['High'] > range_high and daily_bullish:
                entry_price = range_high if USE_PULLBACK_LIMIT else bar['Close']
                entry_price += SLIPPAGE
                
                stop_distance = (range_size * 0.5) if USE_HALFWAY_STOP else range_size
                active_sl = entry_price - stop_distance
                active_tp = entry_price + (stop_distance * RISK_REWARD)
                
                position = "LONG"
                traded_today = True
                initial_risk = entry_price - active_sl
                continue
            
            # Bearish breakout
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
        
        # Manage active trades
        if position == "LONG":
            # Break-even trigger
            if not reached_be and bar['High'] >= (entry_price + initial_risk):
                active_sl = entry_price
                reached_be = True
            
            # Stop loss
            if bar['Low'] <= active_sl:
                pnl_points = (active_sl - entry_price) - SLIPPAGE - (COMMISSION / POINT_VALUE)
                day_pnl += pnl_points * POINT_VALUE
                results.append({
                    "Date": date, 
                    "Type": "LONG", 
                    "Entry": entry_price, 
                    "Exit": active_sl, 
                    "Outcome": "LOSS" if not reached_be else "BE", 
                    "Points": pnl_points
                })
                position = None
                break
            # Take profit
            elif bar['High'] >= active_tp:
                pnl_points = (active_tp - entry_price) - SLIPPAGE - (COMMISSION / POINT_VALUE)
                day_pnl += pnl_points * POINT_VALUE
                results.append({
                    "Date": date, 
                    "Type": "LONG", 
                    "Entry": entry_price, 
                    "Exit": active_tp, 
                    "Outcome": "WIN", 
                    "Points": pnl_points
                })
                position = None
                break
        
        elif position == "SHORT":
            # Break-even trigger
            if not reached_be and bar['Low'] <= (entry_price - initial_risk):
                active_sl = entry_price
                reached_be = True
            
            # Stop loss
            if bar['High'] >= active_sl:
                pnl_points = (entry_price - active_sl) - SLIPPAGE - (COMMISSION / POINT_VALUE)
                day_pnl += pnl_points * POINT_VALUE
                results.append({
                    "Date": date, 
                    "Type": "SHORT", 
                    "Entry": entry_price, 
                    "Exit": active_sl, 
                    "Outcome": "LOSS" if not reached_be else "BE", 
                    "Points": pnl_points
                })
                position = None
                break
            # Take profit
            elif bar['Low'] <= active_tp:
                pnl_points = (entry_price - active_tp) - SLIPPAGE - (COMMISSION / POINT_VALUE)
                day_pnl += pnl_points * POINT_VALUE
                results.append({
                    "Date": date, 
                    "Type": "SHORT", 
                    "Entry": entry_price, 
                    "Exit": active_tp, 
                    "Outcome": "WIN", 
                    "Points": pnl_points
                })
                position = None
                break
    
    # Track daily return
    if day_pnl != 0:
        daily_return_pct = day_pnl / current_equity
        daily_returns_list.append({
            'Date': pd.Timestamp(date),
            'Return': daily_return_pct
        })
        current_equity += day_pnl
        equity_curve.append(current_equity)

# ==========================================
# 4. PREPARE DATA FOR QUANTSTATS
# ==========================================
results_df = pd.DataFrame(results)

if not results_df.empty:
    # Create daily returns series
    daily_returns_df = pd.DataFrame(daily_returns_list)
    if not daily_returns_df.empty:
        daily_returns_df.set_index('Date', inplace=True)
        returns_series = daily_returns_df['Return']
        
        print("\n" + "="*70)
        print("📈 BACKTEST RESULTS SUMMARY")
        print("="*70)
        
        total_trades = len(results_df)
        wins = len(results_df[results_df['Outcome'] == 'WIN'])
        losses = len(results_df[results_df['Outcome'] == 'LOSS'])
        breakevens = len(results_df[results_df['Outcome'] == 'BE'])
        cutoffs = len(results_df[results_df['Outcome'] == 'Time Cutoff'])
        
        total_points = results_df['Points'].sum()
        total_pnl = total_points * POINT_VALUE
        win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
        final_balance = STARTING_CAPITAL + total_pnl
        roi = (total_pnl / STARTING_CAPITAL) * 100
        
        print(f"Starting Balance:     ${STARTING_CAPITAL:,.2f}")
        print(f"Final Balance:        ${final_balance:,.2f}")
        print(f"Total P&L:            ${total_pnl:,.2f}")
        print(f"ROI:                  {roi:.2f}%")
        print(f"\nTotal Trades:         {total_trades}")
        print(f"Wins:                 {wins}")
        print(f"Losses:               {losses}")
        print(f"Breakevens:           {breakevens}")
        print(f"Time Cutoffs:         {cutoffs}")
        print(f"Win Rate:             {win_rate:.2f}%")
        print(f"Net Points:           {total_points:.2f}")
        
        # ==========================================
        # 5. GENERATE QUANTSTATS REPORT
        # ==========================================
        print("\n🎨 Generating QuantStats dashboard...")
        
        # Create HTML tearsheet
        qs.reports.html(
            returns_series,
            benchmark=None,
            title="NQ Opening Range Breakout Strategy",
            output='./orb_strategy_report.html',
            download_filename='orb_strategy_report.html'
        )
        
        print("✅ QuantStats dashboard generated successfully!")
        print("📁 File: orb_strategy_report.html")
        print("\n🔗 Open the HTML file in your browser to view:")
        print("   • Cumulative Returns (Equity Curve)")
        print("   • Drawdown Analysis")
        print("   • Monthly Return Heatmap")
        print("   • Risk Metrics")
        print("   • Performance Statistics")
        
        print("\n" + "="*70)
    else:
        print("⚠️  No daily returns to process for QuantStats")
else:
    print("⚠️  No trades met all criteria")
