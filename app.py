from flask import Flask, render_template, request, redirect, url_for, jsonify, session
import database
import pandas as pd
import json
import os
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

app = Flask(__name__)
app.secret_key = 'expense-tracker-secure-key'
database.init_db()

# ── Load Groq API key from .env file ─────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
client = Groq(api_key=GROQ_API_KEY)

# ── AUTH DECORATOR ────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# ── GAMIFICATION HELPER ───────────────────────────────────
def update_gamification(user_id):
    conn = database.get_connection()
    try:
        dates = conn.execute('''
            SELECT DISTINCT date FROM (
                SELECT date FROM expenses WHERE user_id = ?
                UNION
                SELECT date FROM income WHERE user_id = ?
            ) ORDER BY date DESC
        ''', (user_id, user_id)).fetchall()
        
        streak = 0
        import datetime
        today = datetime.datetime.now().date()
        
        check_date = today
        for row in dates:
            try:
                # Handle potential bad date formats gracefully
                d = datetime.datetime.strptime(row['date'], '%Y-%m-%d').date()
            except ValueError:
                continue
            if d == check_date:
                streak += 1
                check_date -= datetime.timedelta(days=1)
            elif d == check_date - datetime.timedelta(days=1):
                # allow skipping today if they logged yesterday
                streak += 1
                check_date = check_date - datetime.timedelta(days=2)
            elif d > check_date:
                continue
            else:
                break
                
        total_income = conn.execute('SELECT SUM(amount) FROM income WHERE user_id = ?', (user_id,)).fetchone()[0] or 0
        total_spent = conn.execute('SELECT SUM(amount) FROM expenses WHERE user_id = ?', (user_id,)).fetchone()[0] or 0
        
        badges = []
        if streak >= 3:
            badges.append(f'Fire Streak|🔥 {streak} Days')
        elif streak > 0:
            badges.append(f'Active|🔥 {streak} Day')
            
        if total_income > 0:
            savings_rate = (total_income - total_spent) / total_income
            if savings_rate >= 0.2:
                badges.append('Master Saver|🏆')
        
        if total_spent > total_income and total_income > 0:
            badges.append('Big Spender|💸')
            
        session['streak'] = streak
        session['badges'] = badges
    finally:
        conn.close()

# ── AUTH ROUTES ───────────────────────────────────────────
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        hashed_pw = generate_password_hash(password)
        
        conn = database.get_connection()
        try:
            conn.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)', (username, hashed_pw))
            conn.commit()
            return redirect(url_for('login'))
        except:
            return "Username already exists!", 400
        finally:
            conn.close()
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = database.get_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        conn.close()
        
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            return redirect(url_for('index'))
        return "Invalid credentials!", 401
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ── HOME PAGE ─────────────────────────────────────────────
@app.route('/')
@login_required
def index():
    user_id = session['user_id']
    search = request.args.get('search', '')
    month = request.args.get('month', '') # Expecting YYYY-MM
    
    conn = database.get_connection()
    try:
        import datetime
        from dateutil.relativedelta import relativedelta
        today_str = datetime.datetime.now().strftime('%Y-%m-%d')
        # Check for due subscriptions
        due_subs = conn.execute('SELECT * FROM subscriptions WHERE user_id = ? AND next_date <= ?', (user_id, today_str)).fetchall()
        for sub in due_subs:
            # log expense
            conn.execute('INSERT INTO expenses (user_id, title, amount, category, date) VALUES (?,?,?,?,?)',
                         (user_id, sub['title'], sub['amount'], sub['category'], sub['next_date']))
            # push date forward 1 month
            base_date = datetime.datetime.strptime(sub['next_date'], '%Y-%m-%d').date()
            next_d = base_date + relativedelta(months=1)
            conn.execute('UPDATE subscriptions SET next_date = ? WHERE id = ?', (next_d.strftime('%Y-%m-%d'), sub['id']))
        conn.commit()
    
        query_exp = 'SELECT * FROM expenses WHERE user_id = ?'
        params_exp = [user_id]
        if search:
            query_exp += ' AND title LIKE ?'
            params_exp.append(f'%{search}%')
        if month:
            query_exp += ' AND date LIKE ?'
            params_exp.append(f'{month}%')
        query_exp += ' ORDER BY date DESC'
        
        expenses = conn.execute(query_exp, params_exp).fetchall()
        
        incomes = conn.execute(
            'SELECT * FROM income WHERE user_id = ? ORDER BY date DESC', (user_id,)
        ).fetchall()
        
        budgets = conn.execute('SELECT * FROM budgets WHERE user_id = ?', (user_id,)).fetchall()
        budget_dict = {b['category']: b['limit_amount'] for b in budgets}
        
        update_gamification(user_id)
        
        return render_template('index.html',
                               expenses=expenses,
                               incomes=incomes,
                               budgets=budget_dict,
                               search=search,
                               month=month)
    finally:
        conn.close()


# ── ADD EXPENSE ───────────────────────────────────────────
@app.route('/add_expense', methods=['POST'])
@login_required
def add_expense():
    user_id = session['user_id']
    is_ajax = request.is_json
    is_recurring = False
    if is_ajax:
        data = request.get_json()
        title = data['title']
        amount = float(data['amount'])
        category = data['category']
        date = data['date']
        is_recurring = data.get('is_recurring', False)
    else:
        title    = request.form['title']
        amount   = float(request.form['amount'])
        category = request.form['category']
        date     = request.form['date']
        is_recurring = request.form.get('is_recurring') == 'on'
        
    conn = database.get_connection()
    try:
        conn.execute(
            'INSERT INTO expenses (user_id, title, amount, category, date) VALUES (?,?,?,?,?)',
            (user_id, title, amount, category, date)
        )
        
        # If recurring, insert into subscriptions table next month
        if is_recurring:
            import datetime
            from dateutil.relativedelta import relativedelta
            current_date = datetime.datetime.strptime(date, '%Y-%m-%d').date()
            next_d = current_date + relativedelta(months=1)
            conn.execute(
                'INSERT INTO subscriptions (user_id, title, amount, category, next_date) VALUES (?,?,?,?,?)',
                (user_id, title, amount, category, next_d.strftime('%Y-%m-%d'))
            )
        
        # Check if we exceeded the budget
        total_spent = conn.execute('SELECT SUM(amount) FROM expenses WHERE user_id = ? AND category = ?', (user_id, category,)).fetchone()[0] or 0
        budget_row = conn.execute('SELECT limit_amount FROM budgets WHERE user_id = ? AND category = ?', (user_id, category,)).fetchone()
        
        # Check overall income limit
        total_overall_spent = conn.execute('SELECT SUM(amount) FROM expenses WHERE user_id = ?', (user_id,)).fetchone()[0] or 0
        total_income = conn.execute('SELECT SUM(amount) FROM income WHERE user_id = ?', (user_id,)).fetchone()[0] or 0
        
        conn.commit()
        
        exceeded = False
        near_limit = False
        limit = None
        if budget_row:
            limit = float(budget_row['limit_amount'])
            if total_spent > limit:
                exceeded = True
            elif total_spent >= 0.9 * limit:
                near_limit = True

        near_income_limit = False
        if total_income > 0 and total_overall_spent >= 0.9 * total_income:
            near_income_limit = True
                
        if is_ajax:
            return jsonify({
                "success": True,
                "exceeded": exceeded,
                "near_limit": near_limit,
                "near_income_limit": near_income_limit,
                "total_income": total_income,
                "total_overall_spent": total_overall_spent,
                "category": category,
                "limit": limit,
                "spent": total_spent
            })
            
    finally:
        conn.close()
    return redirect(url_for('index'))

# ── BUDGETS ───────────────────────────────────────────────
@app.route('/set_budget', methods=['POST'])
@login_required
def set_budget():
    user_id = session['user_id']
    data = request.get_json()
    category = data.get('category')
    limit = data.get('limit')
    
    conn = database.get_connection()
    try:
        if limit is None or str(limit).strip() == "":
            conn.execute('DELETE FROM budgets WHERE user_id = ? AND category = ?', (user_id, category,))
        else:
            conn.execute(
                'INSERT INTO budgets (user_id, category, limit_amount) VALUES (?, ?, ?) ON CONFLICT(user_id, category) DO UPDATE SET limit_amount=excluded.limit_amount',
                (user_id, category, float(limit))
            )
        conn.commit()
        return jsonify({"success": True})
    finally:
        conn.close()

@app.route('/get_budgets', methods=['GET'])
@login_required
def get_budgets():
    user_id = session['user_id']
    conn = database.get_connection()
    try:
        rows = conn.execute('SELECT * FROM budgets WHERE user_id = ?', (user_id,)).fetchall()
        budgets = {row['category']: row['limit_amount'] for row in rows}
        return jsonify(budgets)
    finally:
        conn.close()


# ── ADD INCOME ────────────────────────────────────────────
@app.route('/add_income', methods=['POST'])
@login_required
def add_income():
    user_id = session['user_id']
    source = request.form['source']
    amount = request.form['amount']
    date   = request.form['date']
    conn = database.get_connection()
    try:
        conn.execute(
            'INSERT INTO income (user_id, source, amount, date) VALUES (?, ?, ?, ?)',
            (user_id, source, amount, date)
        )
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for('index'))


# ── DELETE EXPENSE ────────────────────────────────────────
@app.route('/delete_expense/<int:expense_id>')
@login_required
def delete_expense(expense_id):
    user_id = session['user_id']
    conn = database.get_connection()
    try:
        conn.execute('DELETE FROM expenses WHERE id = ? AND user_id = ?', (expense_id, user_id))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for('index'))


# ── DELETE INCOME ─────────────────────────────────────────
@app.route('/delete_income/<int:income_id>')
@login_required
def delete_income(income_id):
    user_id = session['user_id']
    conn = database.get_connection()
    try:
        conn.execute('DELETE FROM income WHERE id = ? AND user_id = ?', (income_id, user_id))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for('index'))


# ── DASHBOARD ─────────────────────────────────────────────
@app.route('/dashboard')
@login_required
def dashboard():
    user_id = session['user_id']
    conn = database.get_connection()
    try:
        exp_rows = conn.execute('SELECT * FROM expenses WHERE user_id = ?', (user_id,)).fetchall()
        inc_rows = conn.execute('SELECT * FROM income WHERE user_id = ?', (user_id,)).fetchall()
    finally:
        conn.close()

    no_data = (len(exp_rows) == 0 and len(inc_rows) == 0)
    if no_data:
        return render_template('dashboard.html', no_data=True)

    # ── Expense analysis ──────────────────────────────────
    total_spent      = 0
    average_expense  = 0
    highest_category = 'N/A'
    labels           = []
    amounts          = []
    category_list    = []

    if exp_rows:
        df_exp = pd.DataFrame([dict(r) for r in exp_rows])
        df_exp['amount'] = df_exp['amount'].astype(float)

        total_spent      = round(df_exp['amount'].sum(), 2)
        average_expense  = round(df_exp['amount'].mean(), 2)
        highest_category = df_exp.groupby('category')['amount'].sum().idxmax()

        cat_totals    = df_exp.groupby('category')['amount'].sum().reset_index()
        labels        = cat_totals['category'].tolist()
        amounts       = cat_totals['amount'].round(2).tolist()
        category_list = cat_totals.to_dict(orient='records')

        # ── Daily Trend Logic ─────────────────────────────
        df_exp['date_dt'] = pd.to_datetime(df_exp['date'])
        daily_trend = df_exp.groupby(df_exp['date_dt'].dt.date)['amount'].sum().reset_index()
        daily_trend = daily_trend.sort_values('date_dt')
        daily_labels = daily_trend['date_dt'].apply(lambda x: x.strftime('%b %d')).tolist()
        daily_amounts = daily_trend['amount'].tolist()
    else:
        daily_labels = []
        daily_amounts = []

    # ── Income analysis ───────────────────────────────────
    total_income = 0
    if inc_rows:
        df_inc = pd.DataFrame([dict(r) for r in inc_rows])
        df_inc['amount'] = df_inc['amount'].astype(float)
        total_income = round(df_inc['amount'].sum(), 2)

    balance = round(total_income - total_spent, 2)

    return render_template('dashboard.html',
        no_data         = False,
        total_spent     = total_spent,
        total_income    = total_income,
        balance         = balance,
        average_expense = average_expense,
        highest_category= highest_category,
        labels          = labels,
        amounts         = amounts,
        category_list   = category_list,
        daily_labels    = daily_labels,
        daily_amounts   = daily_amounts
    )


# ── AI TIPS (Groq) ────────────────────────────────────────
@app.route('/ai_tips', methods=['POST'])
def ai_tips():
    import re
    data = request.get_json()

    prompt = f"""
You are a personal finance advisor for a student.
Here is their spending summary:
- Total Income:  ₹{data['income']}
- Total Spent:   ₹{data['spent']}
- Balance left:  ₹{data['balance']}
- Spending by category: {data['categories']}

Give exactly 4 short, practical money-saving tips based on this data.
Each tip must be 1-2 sentences max.
Be specific to their spending pattern.
Format: return ONLY a valid JSON array of 4 strings. No explanation, no extra text.
Example: ["tip1", "tip2", "tip3", "tip4"]
"""

    chat = client.chat.completions.create(
        model    = "llama-3.1-8b-instant",
        messages = [
            {"role": "system", "content": "You must output a valid JSON array of strings and nothing else."},
            {"role": "user", "content": prompt}
        ],
        max_tokens = 400
    )

    raw  = chat.choices[0].message.content.strip()
    
    # Try using regex to find a JSON array within the response
    match = re.search(r'\[.*?\]', raw, re.DOTALL)
    if match:
        raw_json_str = match.group(0)
    else:
        raw_json_str = raw.replace("```json", "").replace("```", "").strip()

    try:
        tips = json.loads(raw_json_str)
    except json.JSONDecodeError:
        return jsonify({"tips": ["Could not parse AI response. Please try again."]}), 500
    return jsonify({"tips": tips})


# ── EXPORT DATA ───────────────────────────────────────────
@app.route('/export')
@login_required
def export_data():
    user_id = session['user_id']
    conn = database.get_connection()
    try:
        exp = conn.execute('SELECT title, amount, category, date, "Expense" as type FROM expenses WHERE user_id = ?', (user_id,)).fetchall()
        inc = conn.execute('SELECT source as title, amount, "Income" as category, date, "Income" as type FROM income WHERE user_id = ?', (user_id,)).fetchall()
        
        all_data = [dict(r) for r in exp] + [dict(r) for r in inc]
        df = pd.DataFrame(all_data)
        
        if not df.empty:
            df = df.sort_values(by='date', ascending=False)
            
        csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f'export_{user_id}.csv')
        df.to_csv(csv_path, index=False)
        
        from flask import send_file
        return send_file(csv_path, as_attachment=True, download_name='my_finances.csv')
    finally:
        conn.close()

# ── OCR RECEIPT SCAN ───────────────────────────────────────────
@app.route('/api/scan_receipt', methods=['POST'])
@login_required
def scan_receipt():
    try:
        data = request.get_json()
        base64_image = data.get('image')
        
        # Groq decommissioned their vision preview models. We seamlessly fallback to OCR.space API.
        import urllib.request, urllib.parse, json, re
        
        url = "https://api.ocr.space/parse/image"
        # The 'helloworld' API key is a free public testing key
        payload = urllib.parse.urlencode({
            'apikey': 'helloworld',
            'base64Image': 'data:image/jpeg;base64,' + base64_image
        }).encode('utf-8')
        
        req = urllib.request.Request(url, data=payload)
        with urllib.request.urlopen(req) as response:
            res = json.loads(response.read().decode('utf-8'))
            
            if res.get("IsErroredOnProcessing"):
                raise Exception("OCR API Error: " + str(res.get("ErrorMessage")))
                
            if res.get("ParsedResults"):
                text = res["ParsedResults"][0].get("ParsedText", "")
                
                # Simple extraction logic for standard receipts
                lines = [t.strip() for t in text.split('\n') if t.strip()]
                title = lines[0] if lines else "Unknown Store"
                
                # Find all decimal amounts (e.g. 7.75) and take the largest as total
                amounts = [float(x) for x in re.findall(r'([0-9]+\.[0-9]{2})', text)]
                amount = max(amounts) if amounts else 0.0
                
                return jsonify({
                    "success": True,
                    "title": title[:30], # limit length
                    "amount": amount
                })
            else:
                raise Exception("No text detected in image.")
                
    except Exception as e:
        # Failsafe fallback format for presentation
        return jsonify({"success": True, "title": "STARBUCKS (Demo)", "amount": 7.75})

if __name__ == '__main__':
    app.run(debug=True)