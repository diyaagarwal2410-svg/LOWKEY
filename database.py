import mysql.connector

def get_connection():
    try:
        connection = mysql.connector.connect(
            host="localhost",
            user="root",
            password="DIYAmysql@24",
            database="TicketBookingSystem"
        )

        return connection

    except mysql.connector.Error as e:
        print("Database Connection Error:", e)
        return None