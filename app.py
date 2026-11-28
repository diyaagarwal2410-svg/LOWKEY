from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash
from database import get_connection

app = Flask(__name__)
app.secret_key = "change_this_to_a_secret_key"

def get_database_tables():
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("SHOW TABLES")
    tables = [row[0] for row in cursor.fetchall()]

    cursor.close()
    connection.close()

    return tables

def get_table_columns():
    connection = get_connection()
    cursor = connection.cursor()

    tables = get_database_tables()
    table_columns = {}

    for table in tables:
        cursor.execute(f"DESCRIBE `{table}`")
        columns = cursor.fetchall()

        table_columns[table] = [column[0] for column in columns]

    cursor.close()
    connection.close()

    return table_columns

@app.route('/')
def home():

    connection = get_connection()

    events = []
    categories = []

    search = request.args.get('search', '').strip()
    venue = request.args.get('venue', '').strip()
    date = request.args.get('date', '').strip()
    category = request.args.get('category', '').strip()
    upcoming = request.args.get('upcoming', '')

    if connection:

        cursor = connection.cursor(dictionary=True)

        query = """
            SELECT
                E.event_id,
                E.name,
                E.date,
                E.time,
                E.category,
                V.venue_name,
                V.city,
                MIN(T.price) AS price

            FROM EVENT E

            LEFT JOIN VENUE V
                ON E.venue_id = V.venue_id

            LEFT JOIN TICKET T
                ON E.event_id = T.event_id

            WHERE 1=1
        """

        values = []

        # SEARCH EVENT NAME
        if search:
            query += " AND E.name LIKE %s"
            values.append("%" + search + "%")

        # SEARCH VENUE OR CITY
        if venue:
            query += """
                AND (
                    V.venue_name LIKE %s
                    OR V.city LIKE %s
                )
            """
            values.extend(["%" + venue + "%", "%" + venue + "%"])

        # FILTER BY DATE
        if date:
            query += " AND DATE(E.date) = %s"
            values.append(date)

        # FILTER BY CATEGORY
        if category:
            query += " AND E.category = %s"
            values.append(category)

        # UPCOMING EVENTS ONLY
        if upcoming == "1":
            query += " AND DATE(E.date) >= CURDATE()"

        query += """
            GROUP BY
                E.event_id,
                E.name,
                E.date,
                E.time,
                E.category,
                V.venue_name,
                V.city

            ORDER BY E.date ASC
        """

        cursor.execute(query, values)

        events = cursor.fetchall()

        # FETCH AVAILABLE CATEGORIES
        cursor.execute("""
            SELECT DISTINCT category
            FROM EVENT
            WHERE category IS NOT NULL
            ORDER BY category
        """)

        categories = cursor.fetchall()

        cursor.close()
        connection.close()

    return render_template(
        'index.html',
        events=events,
        categories=categories,
        search=search,
        venue=venue,
        date=date,
        selected_category=category,
        upcoming=upcoming
    )
# EVENT BOOKING

@app.route('/book/<int:event_id>', methods=['GET', 'POST'])
def book_event(event_id):

    connection = get_connection()

    if not connection:
        flash("Database connection failed!")
        return redirect(url_for('home'))

    cursor = connection.cursor(dictionary=True)

    try:

        # FETCH EVENT DETAILS
        cursor.execute("""
            SELECT
                E.event_id,
                E.name,
                E.date,
                E.time,
                E.category,
                V.venue_name,
                V.city
            FROM EVENT E
            LEFT JOIN VENUE V
            ON E.venue_id = V.venue_id
            WHERE E.event_id = %s
        """, (event_id,))

        event = cursor.fetchone()

        if not event:
            flash("Event not found!")
            return redirect(url_for('home'))

        # FETCH AVAILABLE TICKETS
        cursor.execute("""
            SELECT ticket_id, type, price, availability
            FROM TICKET
            WHERE event_id = %s
            AND availability = 'Available'
        """, (event_id,))

        tickets = cursor.fetchall()

        if request.method == 'POST':

            name = request.form.get('name', '').strip()
            email = request.form.get('email', '').strip()
            contact = request.form.get('contact', '').strip()
            ticket_id = request.form.get('ticket_id')
            quantity = request.form.get('quantity')

            if not name or not email or not contact:
                flash("Please fill all customer details.")
                return render_template(
                    'booking.html',
                    event=event,
                    tickets=tickets
                )

            try:
                ticket_id = int(ticket_id)
                quantity = int(quantity)

                if quantity < 1 or quantity > 10:
                    raise ValueError

            except (ValueError, TypeError):
                flash("Please select a valid ticket and quantity.")
                return render_template(
                    'booking.html',
                    event=event,
                    tickets=tickets
                )

            # VERIFY SELECTED TICKET
            cursor.execute("""
                SELECT ticket_id, price
                FROM TICKET
                WHERE ticket_id = %s
                AND event_id = %s
                AND availability = 'Available'
            """, (ticket_id, event_id))

            ticket = cursor.fetchone()

            if not ticket:
                flash("Selected ticket is unavailable.")
                return render_template(
                    'booking.html',
                    event=event,
                    tickets=tickets
                )

            total_amount = float(ticket['price']) * quantity

            # FIND OR CREATE CUSTOMER
            cursor.execute("""
                SELECT customer_id
                FROM CUSTOMER
                WHERE email = %s
            """, (email,))

            customer = cursor.fetchone()

            if customer:

                customer_id = customer['customer_id']

            else:

                cursor.execute("""
                    INSERT INTO CUSTOMER
                    (name, email, contact_details)
                    VALUES (%s, %s, %s)
                """, (name, email, contact))

                customer_id = cursor.lastrowid

            # CREATE BOOKING
            cursor.execute("""
                INSERT INTO BOOKING
                (booking_date, booking_status, customer_id, event_id)
                VALUES (CURDATE(), 'Pending', %s, %s)
            """, (customer_id, event_id))

            booking_id = cursor.lastrowid

            # ADD TICKET TO BOOKING
            cursor.execute("""
                INSERT INTO BOOKING_TICKET
                (booking_id, ticket_id, quantity)
                VALUES (%s, %s, %s)
            """, (booking_id, ticket_id, quantity))

            # CREATE PAYMENT RECORD
            cursor.execute("""
                INSERT INTO PAYMENT
                (amount, date, status, booking_id)
                VALUES (%s, CURDATE(), 'Pending', %s)
            """, (total_amount, booking_id))

            # ADD BOOKING HISTORY
            cursor.execute("""
                INSERT INTO HISTORY
                (previous_status, new_status, action_type,
                 customer_id, booking_id)
                VALUES ('New', 'Pending', 'Booking Created',
                        %s, %s)
            """, (customer_id, booking_id))

            connection.commit()

            return redirect(url_for(
                'booking_success',
                booking_id=booking_id
            ))

    except Exception as e:

        connection.rollback()
        print("BOOKING ERROR:", e)
        flash("Something went wrong while booking. Please try again.")

    finally:

        cursor.close()
        connection.close()

    return render_template(
        'booking.html',
        event=event,
        tickets=tickets
    )


# BOOKING SUCCESS

@app.route('/booking-success/<int:booking_id>')
def booking_success(booking_id):

    connection = get_connection()

    if not connection:
        return redirect(url_for('home'))

    cursor = connection.cursor(dictionary=True)

    cursor.execute("""
        SELECT
            B.booking_id,
            B.booking_date,
            B.booking_status,
            E.name AS event_name,
            E.date AS event_date,
            E.time AS event_time,
            V.venue_name,
            V.city,
            C.name AS customer_name,
            T.type AS ticket_type,
            T.price,
            BT.quantity,
            P.amount,
            P.status AS payment_status

        FROM BOOKING B

        JOIN EVENT E
            ON B.event_id = E.event_id

        JOIN CUSTOMER C
            ON B.customer_id = C.customer_id

        JOIN BOOKING_TICKET BT
            ON B.booking_id = BT.booking_id

        JOIN TICKET T
            ON BT.ticket_id = T.ticket_id

        LEFT JOIN VENUE V
            ON E.venue_id = V.venue_id

        LEFT JOIN PAYMENT P
            ON B.booking_id = P.booking_id

        WHERE B.booking_id = %s
    """, (booking_id,))

    booking = cursor.fetchone()

    cursor.close()
    connection.close()

    if not booking:
        flash("Booking not found!")
        return redirect(url_for('home'))

    return render_template(
        'booking_success.html',
        booking=booking
    )

# ADMIN LOGIN

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():

    if session.get('admin_logged_in'):
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':

        username = request.form.get('username')
        password = request.form.get('password')

        connection = get_connection()

        if connection:

            cursor = connection.cursor(dictionary=True)

            cursor.execute(
                "SELECT * FROM ADMIN WHERE username = %s",
                (username,)
            )

            admin = cursor.fetchone()

            cursor.close()
            connection.close()

            if admin and check_password_hash(
                admin['password_hash'], password
            ):

                session['admin_logged_in'] = True
                session['admin_id'] = admin['admin_id']
                session['admin_username'] = admin['username']

                return redirect(url_for('admin_dashboard'))

            else:
                flash("Invalid username or password!")

        else:
            flash("Database connection failed!")

    return render_template('admin_login.html')


# ADMIN DASHBOARD

@app.route('/admin/dashboard')
def admin_dashboard():

    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))

    connection = get_connection()

    if not connection:
        flash("Database connection failed!")
        return redirect(url_for('admin_login'))

    cursor = connection.cursor(dictionary=True)

    try:

        cursor.execute("SELECT COUNT(*) AS total FROM EVENT")
        total_events = cursor.fetchone()['total']

        cursor.execute("SELECT COUNT(*) AS total FROM CUSTOMER")
        total_customers = cursor.fetchone()['total']

        cursor.execute("SELECT COUNT(*) AS total FROM BOOKING")
        total_bookings = cursor.fetchone()['total']

        cursor.execute("""
            SELECT COALESCE(SUM(amount), 0) AS revenue
            FROM PAYMENT
            WHERE LOWER(status) IN
            ('paid', 'completed', 'success', 'successful')
        """)

        total_revenue = cursor.fetchone()['revenue']

        cursor.execute("""
            SELECT
                B.booking_id,
                B.booking_date,
                B.booking_status,
                C.name AS customer_name,
                E.name AS event_name,
                P.amount,
                P.status AS payment_status
            FROM BOOKING B
            JOIN CUSTOMER C
                ON B.customer_id = C.customer_id
            JOIN EVENT E
                ON B.event_id = E.event_id
            LEFT JOIN PAYMENT P
                ON B.booking_id = P.booking_id
            ORDER BY B.booking_id DESC
            LIMIT 5
        """)

        recent_bookings = cursor.fetchall()

        return render_template(
            'admin_dashboard.html',
            total_events=total_events,
            total_customers=total_customers,
            total_bookings=total_bookings,
            total_revenue=total_revenue,
            recent_bookings=recent_bookings
        )

    except Exception as e:
        print("DASHBOARD ERROR:", e)
        flash("Unable to load dashboard data.")
        return redirect(url_for('admin_login'))

    finally:
        cursor.close()
        connection.close()


# ADMIN SQL CONSOLE

@app.route('/admin/sql-console', methods=['GET', 'POST'])
def sql_console():

    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))

    result = []
    columns = []
    message = ""
    error = ""
    query = ""
    affected_rows = None

    if request.method == 'POST':

        query = request.form.get('query', '').strip()

        if not query:
            error = "Please enter an SQL query."

        else:

            connection = get_connection()

            if connection:

                cursor = connection.cursor(dictionary=True)

                try:

                    # Allow only SELECT, INSERT, UPDATE and DELETE
                    clean_query = query.rstrip().rstrip(';').strip()
                    command = clean_query.split()[0].upper()

                    if command not in ['SELECT', 'INSERT', 'UPDATE', 'DELETE']:
                        raise ValueError("Only SELECT, INSERT, UPDATE and DELETE queries are allowed.")

                    # Prevent multiple SQL statements
                    if ';' in clean_query:
                        raise ValueError("Only one SQL statement can be executed at a time.")

                    cursor.execute(clean_query)

                    if command == 'SELECT':

                        result = cursor.fetchall()

                        if result:
                            columns = list(result[0].keys())

                        message = "Query executed successfully!"

                    else:

                        affected_rows = cursor.rowcount
                        connection.commit()

                        message = "Query executed successfully!"

                except Exception as e:

                    connection.rollback()
                    error = str(e)

                finally:

                    cursor.close()
                    connection.close()

            else:
                error = "Database connection failed!"

    return render_template(
    'sql_console.html',
    result=result,
    columns=columns,
    message=message,
    error=error,
    query=query,
    affected_rows=affected_rows,
    tables=get_database_tables(),
    table_columns=get_table_columns()

    )


# ADMIN LOGOUT

@app.route('/admin/logout')
def admin_logout():

    session.clear()

    return redirect(url_for('admin_login'))

@app.route('/test-db')
def test_database():

    connection = get_connection()

    if connection:
        connection.close()
        return "MySQL Database Connected Successfully!"

    return "Database Connection Failed!"


if __name__ == '__main__':
    app.run(debug=True)