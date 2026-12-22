import os
from database import get_connection
from dotenv import load_dotenv

load_dotenv()
from flask import (
    Flask, render_template, request,
    redirect, url_for, session, flash
)
from werkzeug.security import generate_password_hash, check_password_hash
from database import get_connection
from functools import wraps
from datetime import date

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")


def login_required(role=None):
    def decorator(function):
        @wraps(function)
        def wrapper(*args, **kwargs):
            if 'user_id' not in session:
                return redirect(url_for('login'))

            if role and session.get('role') != role:
                flash("Access denied.")
                return redirect(url_for('home'))

            return function(*args, **kwargs)
        return wrapper
    return decorator


@app.route('/')
def home():
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password']

        if not name or not email or len(password) < 8:
            flash("Enter valid details. Password must be at least 8 characters.")
            return redirect(url_for('register'))

        conn = get_connection()
        if not conn:
            flash("Database connection failed.")
            return redirect(url_for('register'))

        cursor = conn.cursor()
        try:
            hashed_password = generate_password_hash(password)

            cursor.execute(
                "INSERT INTO users (name,email,password,role) "
                "VALUES (%s,%s,%s,'patient')",
                (name, email, hashed_password)
            )
            conn.commit()
            flash("Registration successful. Please login.")
            return redirect(url_for('login'))

        except Exception:
            conn.rollback()
            flash("Email already registered or registration failed.")
        finally:
            cursor.close()
            conn.close()

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']

        conn = get_connection()
        if not conn:
            flash("Database connection failed.")
            return redirect(url_for('login'))

        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT * FROM users WHERE email=%s",
                (email,)
            )
            user = cursor.fetchone()

            if user and check_password_hash(user['password'], password):
                session.clear()
                session['user_id'] = user['id']
                session['name'] = user['name']
                session['role'] = user['role']

                if user['role'] == 'admin':
                    return redirect(url_for('admin_dashboard'))
                elif user['role'] == 'doctor':
                    return redirect(url_for('doctor_dashboard'))
                return redirect(url_for('patient_dashboard'))

            flash("Invalid email or password.")

        finally:
            cursor.close()
            conn.close()

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('home'))


@app.route('/patient-dashboard')
@login_required('patient')
def patient_dashboard():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT a.*, u.name AS doctor_name
            FROM appointments a
            JOIN users u ON a.doctor_id = u.id
            WHERE a.patient_id = %s
            ORDER BY a.appointment_date DESC
        """, (session['user_id'],))

        appointments = cursor.fetchall()

        return render_template(
            'patient_dashboard.html',
            name=session['name'],
            appointments=appointments
        )
    finally:
        cursor.close()
        conn.close()


@app.route('/book-appointment', methods=['GET', 'POST'])
@login_required('patient')
def book_appointment():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute(
            "SELECT id,name FROM users WHERE role='doctor'"
        )
        doctors = cursor.fetchall()

        if request.method == 'POST':
            doctor_id = request.form['doctor_id']
            appointment_date = request.form['appointment_date']
            appointment_time = request.form['appointment_time']
            reason = request.form['reason'].strip()

            try:
                selected_date = date.fromisoformat(appointment_date)
                if selected_date < date.today():
                    flash("Choose a future date.")
                    return render_template(
                        'book_appointment.html', doctors=doctors
                    )
            except ValueError:
                flash("Invalid appointment date.")
                return render_template(
                    'book_appointment.html', doctors=doctors
                )

            cursor.execute("""
                SELECT id FROM appointments
                WHERE doctor_id=%s
                AND appointment_date=%s
                AND appointment_time=%s
                AND status != 'Cancelled'
            """, (doctor_id, appointment_date, appointment_time))

            if cursor.fetchone():
                flash("This time slot is already booked.")
            else:
                cursor.execute("""
                    INSERT INTO appointments
                    (patient_id, doctor_id, appointment_date,
                     appointment_time, reason)
                    VALUES (%s,%s,%s,%s,%s)
                """, (
                    session['user_id'], doctor_id,
                    appointment_date, appointment_time, reason
                ))
                conn.commit()
                flash("Appointment booked successfully!")
                return redirect(url_for('patient_dashboard'))

        return render_template(
            'book_appointment.html', doctors=doctors
        )
    finally:
        cursor.close()
        conn.close()


@app.route('/cancel-appointment/<int:appointment_id>', methods=['POST'])
@login_required('patient')
def cancel_appointment(appointment_id):
    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            UPDATE appointments
            SET status='Cancelled'
            WHERE id=%s AND patient_id=%s
            AND status='Pending'
        """, (appointment_id, session['user_id']))

        conn.commit()
        flash("Appointment cancelled if it was pending.")
    finally:
        cursor.close()
        conn.close()

    return redirect(url_for('patient_dashboard'))


@app.route('/doctor-dashboard')
@login_required('doctor')
def doctor_dashboard():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT a.*, u.name AS patient_name
            FROM appointments a
            JOIN users u ON a.patient_id=u.id
            WHERE a.doctor_id=%s
            ORDER BY a.appointment_date, a.appointment_time
        """, (session['user_id'],))

        appointments = cursor.fetchall()

        return render_template(
            'doctor_dashboard.html',
            appointments=appointments
        )
    finally:
        cursor.close()
        conn.close()


@app.route('/admin-dashboard')
@login_required('admin')
def admin_dashboard():
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
            (SELECT COUNT(*) FROM users WHERE role='patient')
            AS total_patients,
            (SELECT COUNT(*) FROM users WHERE role='doctor')
            AS total_doctors,
            (SELECT COUNT(*) FROM appointments)
            AS total_appointments
        """)

        counts = cursor.fetchone()

        cursor.execute("""
            SELECT a.*, p.name AS patient_name,
            d.name AS doctor_name
            FROM appointments a
            JOIN users p ON a.patient_id=p.id
            JOIN users d ON a.doctor_id=d.id
            ORDER BY a.appointment_date DESC
        """)

        appointments = cursor.fetchall()

        return render_template(
            'admin_dashboard.html',
            **counts,
            appointments=appointments
        )
    finally:
        cursor.close()
        conn.close()


@app.route('/update-appointment/<int:appointment_id>/<status>',
           methods=['POST'])
@login_required('doctor')
def update_appointment(appointment_id, status):
    if status not in ('Approved', 'Cancelled'):
        return redirect(url_for('doctor_dashboard'))

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            UPDATE appointments
            SET status=%s
            WHERE id=%s AND doctor_id=%s AND status='Pending'
        """, (status, appointment_id, session['user_id']))
        conn.commit()
    finally:
        cursor.close()
        conn.close()

    return redirect(url_for('doctor_dashboard'))
@app.route('/test-db')
def test_db():
    connection = get_connection()

    if connection:
        connection.close()
        return "Database connected successfully!"

    return "Database connection failed!"

if __name__ == '__main__':
    app.run(debug=True)