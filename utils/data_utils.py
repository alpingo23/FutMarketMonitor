"""
Data processing and profit calculations
"""

from typing import Dict, Any

def calculate_profit_signals(player_data: Dict[str, Any]) -> Dict[str, Any]:
    """Calculate profits and trading signals"""
    
    inline_lowest = player_data.get("inline_lowest", 0)
    sales_avg = player_data.get("sales_avg", 0)
    other_prices = player_data.get("_raw_other_prices", [])
    
    # Calculate after-tax profits for each price level
    profits = []
    for i, price in enumerate(other_prices[:4]):
        if price > 0 and inline_lowest > 0:
            after_tax_price = int(price * 0.95)
            profit = after_tax_price - inline_lowest
            player_data[f"p{i+1}_profit"] = profit
            profits.append(profit)
        else:
            player_data[f"p{i+1}_profit"] = 0
            profits.append(0)
    
    # Average profit calculation
    if inline_lowest > 0 and sales_avg > 0:
        avg_after_tax = int(sales_avg * 0.95)
        avg_profit = avg_after_tax - inline_lowest
        player_data["avg_profit_after_tax"] = avg_profit
    else:
        player_data["avg_profit_after_tax"] = 0
        avg_profit = 0
    
    # Signal generation
    signal = generate_trading_signal(profits, avg_profit, inline_lowest, sales_avg)
    player_data["signal"] = signal
    
    # Strong buy price calculation
    strong_buy_price = calculate_strong_buy_price(inline_lowest, sales_avg)
    player_data["strong_buy_price"] = strong_buy_price
    
    return player_data

def generate_trading_signal(profits: list, avg_profit: int, inline_lowest: int, sales_avg: int) -> str:
    """Generate trading signal based on profit analysis"""
    
    if inline_lowest == 0 or sales_avg == 0 or not profits:
        return "NO DATA"
    
    # Find first profitable position
    profitable_position = None
    for i, profit in enumerate(profits):
        if profit >= 5000:  # 5K minimum profit threshold
            profitable_position = i
            break
    
    if profitable_position is None:
        return "DON'T BUY"
    
    # Signal based on position and average profit
    if profitable_position == 0:  # P1 is profitable
        # Strong buy requires both P1 and average to be profitable
        if avg_profit >= 5000:
            return "STRONG BUY"
        else:
            return "BUY"
    elif profitable_position == 1:  # P2 is profitable
        return "BUY"
    elif profitable_position == 2:  # P3 is profitable
        return "NEUTRAL"
    elif profitable_position == 3:  # P4 is profitable
        return "WAIT"
    
    return "DON'T BUY"

def calculate_strong_buy_price(inline_lowest: int, sales_avg: int) -> int:
    """Calculate the price needed for strong buy signal"""
    
    if not inline_lowest or not sales_avg:
        return 0
    
    # Strong buy requires both conditions:
    # 1. P1 after-tax profit >= 5000
    # 2. Average after-tax profit >= 5000
    
    # Target prices to achieve 5K profit
    p1_target = int(inline_lowest * 0.95) - 5000  # P1 target inline price
    avg_target = int(sales_avg * 0.95) - 5000     # Average target inline price
    
    # Take the minimum (most restrictive)
    if p1_target > 0 and avg_target > 0:
        return min(p1_target, avg_target)
    
    return 0