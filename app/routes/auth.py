import uuid
import logging
from datetime import datetime, timezone, timedelta
from flask import Blueprint, render_template, redirect, url_for, flash, request, session, current_app
from flask_login import login_user, logout_user, login_required, current_user
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, BooleanField
from wtforms.validators import DataRequired
import bcrypt

security_log = logging.getLogger('hms.security')

from app import db, limiter
from app.models.user import User
from app.models.audit import AuditLog

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class LoginForm(FlaskForm):
    username = StringField('Usuario', validators=[DataRequired()])
    password = PasswordField('Contraseña', validators=[DataRequired()])
    remember_me = BooleanField('Mantener sesión')


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.dashboard'))

    form = LoginForm()

    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()

        if not user or not user.is_active:
            security_log.warning('LOGIN_FAILED ip=%s user=%s reason=unknown_user',
                                 request.remote_addr, form.username.data)
            flash('Usuario o contraseña incorrectos.', 'danger')
            return render_template('auth/login.html', form=form)

        if user.is_locked():
            security_log.warning('LOGIN_FAILED ip=%s user=%s reason=account_locked',
                                 request.remote_addr, form.username.data)
            flash('Cuenta bloqueada temporalmente. Intenta en 15 minutos.', 'danger')
            return render_template('auth/login.html', form=form)

        password_ok = bcrypt.checkpw(
            form.password.data.encode('utf-8'),
            user.password_hash.encode('utf-8')
        )

        if not password_ok:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                user.locked_until = (datetime.now(timezone.utc) + timedelta(minutes=LOCKOUT_MINUTES)).replace(tzinfo=None)
                security_log.warning('LOGIN_FAILED ip=%s user=%s reason=bad_password attempts=%d ACCOUNT_LOCKED',
                                     request.remote_addr, form.username.data, user.failed_login_attempts)
                flash('Demasiados intentos fallidos. Cuenta bloqueada 15 minutos.', 'danger')
            else:
                remaining = MAX_FAILED_ATTEMPTS - user.failed_login_attempts
                security_log.warning('LOGIN_FAILED ip=%s user=%s reason=bad_password attempts=%d',
                                     request.remote_addr, form.username.data, user.failed_login_attempts)
                flash(f'Usuario o contraseña incorrectos. {remaining} intentos restantes.', 'danger')
            db.session.commit()
            return render_template('auth/login.html', form=form)

        # Login exitoso
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login = datetime.now(timezone.utc)
        # Token de sesión único — invalida sesiones anteriores del mismo usuario
        token = str(uuid.uuid4())
        user.session_token = token
        db.session.commit()

        session.permanent = True   # aplica PERMANENT_SESSION_LIFETIME (8 h)
        login_user(user, remember=False)
        session['session_token'] = token
        session['last_activity'] = datetime.now(timezone.utc).timestamp()

        db.session.add(AuditLog(
            user_id=user.id,
            action='LOGIN',
            ip_address=request.remote_addr,
        ))
        db.session.commit()

        next_page = request.args.get('next')
        # Reject absolute URLs to prevent open redirect to external sites
        if next_page and (next_page.startswith('//') or '://' in next_page):
            next_page = None
        return redirect(next_page or url_for('main.dashboard'))

    return render_template('auth/login.html', form=form)


@auth_bp.route('/logout')
@login_required
def logout():
    db.session.add(AuditLog(
        user_id=current_user.id,
        action='LOGOUT',
        ip_address=request.remote_addr,
    ))
    current_user.session_token = None
    db.session.commit()
    logout_user()
    session.clear()
    flash('Sesión cerrada correctamente.', 'success')
    return redirect(url_for('auth.login'))


@auth_bp.route('/sesion-expirada')
def sesion_expirada():
    logout_user()
    session.clear()
    return redirect(url_for('auth.login'))
