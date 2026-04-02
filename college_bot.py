#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Telegram бот для приемной комиссии КГБ ПОУ ВМК ЦПК
Разработка для дипломной работы
"""

import logging
import mysql.connector
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

# ==================== НАСТРОЙКИ ====================
# Токен бота (получить у @BotFather в Telegram)
BOT_TOKEN = "7352537860:AAEeRh94rWKdCJeREA5BnSSLkomoXIZLU5M"

# Настройки базы данных MySQL (XAMPP)
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '',
    'database': 'college_bot',
    'port': 3306
}

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==================== РАБОТА С БАЗОЙ ДАННЫХ ====================

def get_db_connection():
    """Получение соединения с базой данных"""
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        return conn
    except mysql.connector.Error as err:
        logger.error(f"Ошибка подключения к БД: {err}")
        return None

def get_or_create_user(tg_chat_id, full_name=None, phone=None, email=None):
    """Получение или создание пользователя"""
    conn = get_db_connection()
    if not conn:
        return None
    
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM users WHERE tg_chat_id = %s", (tg_chat_id,))
    user = cursor.fetchone()
    
    if not user:
        cursor.execute("""
            INSERT INTO users (tg_chat_id, full_name, phone, email, role)
            VALUES (%s, %s, %s, %s, 'applicant')
        """, (tg_chat_id, full_name, phone, email))
        conn.commit()
        user_id = cursor.lastrowid
        
        cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        user = cursor.fetchone()
    elif full_name and not user['full_name']:
        cursor.execute("""
            UPDATE users 
            SET full_name = COALESCE(%s, full_name),
                phone = COALESCE(%s, phone),
                email = COALESCE(%s, email),
                updated_at = CURRENT_TIMESTAMP
            WHERE tg_chat_id = %s
        """, (full_name, phone, email, tg_chat_id))
        conn.commit()
        
        cursor.execute("SELECT * FROM users WHERE tg_chat_id = %s", (tg_chat_id,))
        user = cursor.fetchone()
    
    cursor.close()
    conn.close()
    return user

def get_specialties():
    """Получение списка специальностей"""
    conn = get_db_connection()
    if not conn:
        return []
    
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id, code, name, budget_places, paid_places FROM specialties ORDER BY code")
    specialties = cursor.fetchall()
    
    cursor.close()
    conn.close()
    return specialties

def get_user_applications(user_id):
    """Получение заявлений пользователя"""
    conn = get_db_connection()
    if not conn:
        return []
    
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT a.id, a.status, a.admin_comment, a.submitted_at, a.updated_at,
               s.code, s.name as specialty_name
        FROM applications a
        JOIN specialties s ON a.specialty_id = s.id
        WHERE a.user_id = %s
        ORDER BY a.created_at DESC
    """, (user_id,))
    applications = cursor.fetchall()
    
    cursor.close()
    conn.close()
    return applications

def create_application(user_id, specialty_id):
    """Создание нового заявления"""
    conn = get_db_connection()
    if not conn:
        return None
    
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO applications (user_id, specialty_id, status, submitted_at)
        VALUES (%s, %s, 'submitted', NOW())
    """, (user_id, specialty_id))
    conn.commit()
    app_id = cursor.lastrowid
    
    cursor.close()
    conn.close()
    return app_id

def update_application_status(application_id, status, comment=None):
    """Обновление статуса заявления"""
    conn = get_db_connection()
    if not conn:
        return False
    
    cursor = conn.cursor()
    if comment:
        cursor.execute("""
            UPDATE applications 
            SET status = %s, admin_comment = %s, updated_at = NOW()
            WHERE id = %s
        """, (status, comment, application_id))
    else:
        cursor.execute("""
            UPDATE applications 
            SET status = %s, updated_at = NOW()
            WHERE id = %s
        """, (status, application_id))
    conn.commit()
    
    cursor.close()
    conn.close()
    return True

def get_application_stats():
    """Получение статистики по заявлениям"""
    conn = get_db_connection()
    if not conn:
        return []
    
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT 
            s.code,
            s.name,
            COUNT(a.id) AS total_applications,
            SUM(CASE WHEN a.status = 'accepted' THEN 1 ELSE 0 END) AS accepted,
            SUM(CASE WHEN a.status = 'under_review' THEN 1 ELSE 0 END) AS under_review,
            SUM(CASE WHEN a.status = 'rejected' THEN 1 ELSE 0 END) AS rejected
        FROM specialties s
        LEFT JOIN applications a ON s.id = a.specialty_id
        GROUP BY s.id, s.code, s.name
        ORDER BY total_applications DESC
    """)
    stats = cursor.fetchall()
    
    cursor.close()
    conn.close()
    return stats

def save_document_info(application_id, doc_type, file_name, file_path):
    """Сохранение информации о документе"""
    conn = get_db_connection()
    if not conn:
        return False
    
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO documents (application_id, doc_type, file_name, file_path)
        VALUES (%s, %s, %s, %s)
    """, (application_id, doc_type, file_name, file_path))
    conn.commit()
    
    cursor.close()
    conn.close()
    return True

def get_contract_info(application_id):
    """Получение информации о договоре"""
    conn = get_db_connection()
    if not conn:
        return None
    
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT c.contract_number, c.signed_date, c.file_path, c.payment_amount,
               u.full_name, s.name as specialty_name
        FROM contracts c
        JOIN applications a ON c.application_id = a.id
        JOIN users u ON a.user_id = u.id
        JOIN specialties s ON a.specialty_id = s.id
        WHERE c.application_id = %s
    """, (application_id,))
    contract = cursor.fetchone()
    
    cursor.close()
    conn.close()
    return contract

def create_sample_contract(application_id, user_id, specialty_id):
    """Создание образца договора (для демонстрации)"""
    conn = get_db_connection()
    if not conn:
        return False
    
    cursor = conn.cursor()
    
    cursor.execute("SELECT id FROM contracts WHERE application_id = %s", (application_id,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return True
    
    contract_number = f"ДОГ-{application_id}-{datetime.now().year}"
    cursor.execute("""
        INSERT INTO contracts (application_id, contract_number, signed_date, payment_amount)
        VALUES (%s, %s, CURDATE(), %s)
    """, (application_id, contract_number, 0.00))
    
    conn.commit()
    
    cursor.close()
    conn.close()
    return True

# ==================== ОБРАБОТЧИКИ КОМАНД ====================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.effective_user
    tg_chat_id = update.effective_chat.id
    
    db_user = get_or_create_user(tg_chat_id, user.full_name)
    
    if not db_user:
        await update.message.reply_text("❌ Ошибка подключения к базе данных. Попробуйте позже.")
        return
    
    if db_user['role'] == 'admin':
        keyboard = [
            [KeyboardButton("📋 Список заявлений")],
            [KeyboardButton("📊 Статистика")],
            [KeyboardButton("ℹ️ Помощь")]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        
        await update.message.reply_text(
            f"👋 Здравствуйте, {user.full_name}!\n\n"
            f"Вы вошли как **администратор** приемной комиссии КГБ ПОУ ВМК ЦПК.\n\n"
            f"Доступные функции:\n"
            f"• 📋 Просмотр и обработка заявлений\n"
            f"• 📊 Статистика приемной кампании\n\n"
            f"Выберите действие:",
            reply_markup=reply_markup,
            parse_mode='Markdown'
        )
    else:
        keyboard = [
            [KeyboardButton("📚 Специальности")],
            [KeyboardButton("📝 Мои заявления")],
            [KeyboardButton("📄 Документы")],
            [KeyboardButton("ℹ️ Помощь")]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        
        await update.message.reply_text(
            f"🎓 Добро пожаловать, {user.full_name}!\n\n"
            f"Я бот приемной комиссии **КГБ ПОУ ВМК ЦПК**.\n\n"
            f"Я помогу вам:\n"
            f"✅ Ознакомиться со специальностями\n"
            f"✅ Подать заявление на обучение\n"
            f"✅ Отслеживать статус заявления\n"
            f"✅ Получить документы после зачисления\n\n"
            f"Выберите действие:",
            reply_markup=reply_markup,
            parse_mode='Markdown'
        )

async def handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик кнопок меню"""
    text = update.message.text
    user_id = update.effective_chat.id
    
    db_user = get_or_create_user(user_id)
    
    if text == "📚 Специальности":
        await show_specialties(update, context)
    elif text == "📝 Мои заявления":
        await show_my_applications(update, context, db_user)
    elif text == "📄 Документы":
        await show_documents_menu(update, context, db_user)
    elif text == "📋 Список заявлений":
        if db_user and db_user['role'] == 'admin':
            await show_admin_applications(update, context)
    elif text == "📊 Статистика":
        if db_user and db_user['role'] == 'admin':
            await show_statistics(update, context)
    elif text == "ℹ️ Помощь":
        await help_command(update, context)

async def show_specialties(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать список специальностей"""
    specialties = get_specialties()
    
    if not specialties:
        await update.message.reply_text("❌ Не удалось загрузить список специальностей.")
        return
    
    message = "🏛️ **Специальности КГБ ПОУ ВМК ЦПК:**\n\n"
    
    for spec in specialties:
        message += f"📌 *{spec['code']} - {spec['name']}*\n"
        message += f"   🎓 Бюджетных мест: {spec['budget_places']}\n"
        message += f"   💰 Платных мест: {spec['paid_places']}\n\n"
    
    keyboard = [[InlineKeyboardButton("✍️ Подать заявление", callback_data="apply_start")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(message, parse_mode='Markdown', reply_markup=reply_markup)

async def show_my_applications(update: Update, context: ContextTypes.DEFAULT_TYPE, db_user):
    """Показать заявления пользователя"""
    applications = get_user_applications(db_user['id'])
    
    if not applications:
        await update.message.reply_text(
            "📭 У вас пока нет поданных заявлений.\n\n"
            "Чтобы подать заявление, выберите в меню 📚 Специальности и нажмите 'Подать заявление'."
        )
        return
    
    status_translation = {
        'draft': '📝 Черновик',
        'submitted': '⏳ Отправлено на рассмотрение',
        'under_review': '🔍 На рассмотрении',
        'accepted': '✅ Принято',
        'rejected': '❌ Отказано'
    }
    
    for app in applications:
        status_text = status_translation.get(app['status'], app['status'])
        message = f"📋 *{app['code']} - {app['specialty_name']}*\n"
        message += f"Статус: {status_text}\n"
        if app['admin_comment']:
            message += f"Комментарий: {app['admin_comment']}\n"
        if app['submitted_at']:
            message += f"Дата подачи: {app['submitted_at'].strftime('%d.%m.%Y')}\n"
        
        if app['status'] == 'accepted':
            keyboard = [[InlineKeyboardButton("📄 Получить договор", callback_data=f"get_contract_{app['id']}")]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            await update.message.reply_text(message, parse_mode='Markdown', reply_markup=reply_markup)
        else:
            await update.message.reply_text(message, parse_mode='Markdown')

async def show_admin_applications(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать список заявлений для администратора"""
    conn = get_db_connection()
    if not conn:
        await update.message.reply_text("❌ Ошибка подключения к БД")
        return
    
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT a.id, u.full_name, u.phone, u.email,
               s.code, s.name as specialty_name,
               a.status, a.submitted_at
        FROM applications a
        JOIN users u ON a.user_id = u.id
        JOIN specialties s ON a.specialty_id = s.id
        WHERE a.status != 'draft'
        ORDER BY a.submitted_at DESC
        LIMIT 20
    """)
    applications = cursor.fetchall()
    cursor.close()
    conn.close()
    
    if not applications:
        await update.message.reply_text("Нет активных заявлений.")
        return
    
    for app in applications:
        message = f"📌 *Заявление №{app['id']}*\n"
        message += f"👤 {app['full_name']}\n"
        message += f"📞 {app['phone']}\n"
        message += f"📧 {app['email']}\n"
        message += f"🎓 {app['code']} - {app['specialty_name']}\n"
        message += f"📅 Подано: {app['submitted_at'].strftime('%d.%m.%Y') if app['submitted_at'] else 'Не указано'}\n"
        message += f"📊 Текущий статус: *{app['status']}*\n"
        
        keyboard = []
        if app['status'] == 'submitted':
            keyboard.append([InlineKeyboardButton("🔍 Взять в работу", callback_data=f"admin_status_{app['id']}_under_review")])
        elif app['status'] == 'under_review':
            keyboard.append([
                InlineKeyboardButton("✅ Зачислить", callback_data=f"admin_status_{app['id']}_accepted"),
                InlineKeyboardButton("❌ Отказать", callback_data=f"admin_status_{app['id']}_rejected")
            ])
        
        if keyboard:
            reply_markup = InlineKeyboardMarkup(keyboard)
            await update.message.reply_text(message, parse_mode='Markdown', reply_markup=reply_markup)
        else:
            await update.message.reply_text(message, parse_mode='Markdown')

async def show_statistics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать статистику приемной кампании"""
    stats = get_application_stats()
    
    if not stats:
        await update.message.reply_text("❌ Не удалось загрузить статистику.")
        return
    
    message = "📊 **Статистика приемной кампании 2026:**\n\n"
    
    total_apps = sum(s['total_applications'] for s in stats)
    total_accepted = sum(s['accepted'] for s in stats)
    
    message += f"📈 Всего заявлений: *{total_apps}*\n"
    message += f"✅ Зачислено: *{total_accepted}*\n"
    message += f"📊 Процент зачисления: *{round(total_accepted/total_apps*100 if total_apps > 0 else 0, 1)}%*\n\n"
    
    message += "🏛️ **По специальностям:**\n"
    for spec in stats:
        if spec['total_applications'] > 0:
            message += f"• *{spec['code']}*: {spec['total_applications']} заявлений, принято {spec['accepted']}\n"
    
    await update.message.reply_text(message, parse_mode='Markdown')

async def show_documents_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, db_user):
    """Показать меню документов"""
    keyboard = [
        [InlineKeyboardButton("📋 Список документов для поступления", callback_data="docs_list")],
        [InlineKeyboardButton("📤 Загрузить документы", callback_data="upload_docs")],
        [InlineKeyboardButton("📄 Мои загруженные документы", callback_data="my_docs")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        "📁 **Документы для поступления**\n\n"
        "Для успешного зачисления необходимо предоставить:\n"
        "• Паспорт гражданина РФ\n"
        "• Аттестат об образовании\n"
        "• СНИЛС\n"
        "• Медицинская справка 086-У\n\n"
        "Выберите действие:",
        parse_mode='Markdown',
        reply_markup=reply_markup
    )

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик callback-запросов (кнопки)"""
    query = update.callback_query
    await query.answer()
    
    data = query.data
    
    if data == "apply_start":
        await start_application(update, context)
    
    elif data == "docs_list":
        await query.edit_message_text(
            "📋 **Перечень документов для поступления:**\n\n"
            "1. **Паспорт** гражданина РФ (копия)\n"
            "2. **Аттестат** о среднем общем образовании (копия)\n"
            "3. **СНИЛС** (копия)\n"
            "4. **Медицинская справка** форма 086-У\n"
            "5. **Фотографии** 3x4 (2 шт.)\n\n"
            "⚠️ Документы принимаются в электронном виде (фото/скан) через данного бота.",
            parse_mode='Markdown'
        )
    
    elif data == "upload_docs":
        context.user_data['uploading_doc'] = True
        keyboard = [
            [InlineKeyboardButton("Паспорт", callback_data="doc_type_passport")],
            [InlineKeyboardButton("Аттестат", callback_data="doc_type_diploma")],
            [InlineKeyboardButton("СНИЛС", callback_data="doc_type_snils")],
            [InlineKeyboardButton("Медсправка", callback_data="doc_type_medical")],
            [InlineKeyboardButton("Отмена", callback_data="cancel_upload")]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(
            "📤 **Выберите тип документа для загрузки:**",
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
    
    elif data.startswith("doc_type_"):
        doc_type = data.replace("doc_type_", "")
        doc_type_names = {
            'passport': 'паспорт',
            'diploma': 'аттестат',
            'snils': 'СНИЛС',
            'medical': 'медицинскую справку'
        }
        
        context.user_data['doc_type'] = doc_type
        await query.edit_message_text(
            f"📎 Пожалуйста, отправьте файл с **{doc_type_names.get(doc_type, 'документом')}**.\n\n"
            f"Допустимые форматы: JPG, PNG, PDF",
            parse_mode='Markdown'
        )
    
    elif data == "cancel_upload":
        context.user_data.clear()
        await query.edit_message_text("❌ Загрузка документов отменена.")
    
    elif data.startswith("admin_status_"):
        parts = data.split("_")
        app_id = parts[2]
        new_status = parts[3]
        
        status_names = {
            'under_review': 'на рассмотрение',
            'accepted': 'зачислен',
            'rejected': 'отказано'
        }
        
        update_application_status(app_id, new_status, f"Статус изменен администратором на {new_status}")
        
        if new_status == 'accepted':
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)
            cursor.execute("SELECT user_id, specialty_id FROM applications WHERE id = %s", (app_id,))
            app = cursor.fetchone()
            cursor.close()
            conn.close()
            
            if app:
                create_sample_contract(app_id, app['user_id'], app['specialty_id'])
        
        await query.edit_message_text(
            f"✅ Статус заявления №{app_id} изменен на **{status_names.get(new_status, new_status)}**.",
            parse_mode='Markdown'
        )
    
    elif data.startswith("get_contract_"):
        app_id = int(data.replace("get_contract_", ""))
        contract = get_contract_info(app_id)
        
        if contract:
            message = f"📄 **Договор об образовании**\n\n"
            message += f"Номер договора: *{contract['contract_number']}*\n"
            message += f"Дата подписания: *{contract['signed_date'].strftime('%d.%m.%Y')}*\n"
            message += f"Студент: *{contract['full_name']}*\n"
            message += f"Специальность: *{contract['specialty_name']}*\n"
            
            if contract['payment_amount'] and contract['payment_amount'] > 0:
                message += f"Стоимость обучения: *{contract['payment_amount']} руб./год*\n"
            else:
                message += f"Форма обучения: *Бюджетная*\n"
            
            message += f"\n📌 Договор сформирован. Оригинал можно получить в приемной комиссии."
            
            keyboard = [[InlineKeyboardButton("📥 Скачать договор (PDF)", callback_data=f"download_contract_{app_id}")]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await query.edit_message_text(message, parse_mode='Markdown', reply_markup=reply_markup)
        else:
            await query.edit_message_text(
                "❌ Договор еще не сформирован. Ожидайте решения приемной комиссии.",
                parse_mode='Markdown'
            )
    
    elif data == "my_docs":
        await query.edit_message_text(
            "📄 **Ваши загруженные документы**\n\n"
            "Для просмотра загруженных документов перейдите в раздел 'Мои заявления'.\n"
            "После подачи заявления все документы будут привязаны к нему автоматически.\n\n"
            "⚠️ Если вы еще не подали заявление, сначала выберите специальность и создайте заявление.",
            parse_mode='Markdown'
        )

async def start_application(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Начало процесса подачи заявления"""
    specialties = get_specialties()
    
    if not specialties:
        await update.callback_query.edit_message_text("❌ Не удалось загрузить список специальностей.")
        return
    
    keyboard = []
    for spec in specialties:
        keyboard.append([InlineKeyboardButton(
            f"{spec['code']} - {spec['name']}", 
            callback_data=f"select_spec_{spec['id']}"
        )])
    keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel_application")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.callback_query.edit_message_text(
        "🎓 **Выберите специальность** для подачи заявления:\n\n"
        "После выбора специальности вы сможете загрузить необходимые документы.",
        parse_mode='Markdown',
        reply_markup=reply_markup
    )

async def handle_callback_specialty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик выбора специальности"""
    query = update.callback_query
    await query.answer()
    
    if query.data == "cancel_application":
        await query.edit_message_text("❌ Подача заявления отменена.")
        return
    
    if query.data.startswith("select_spec_"):
        specialty_id = int(query.data.replace("select_spec_", ""))
        user_id = query.from_user.id
        
        db_user = get_or_create_user(user_id)
        
        if not db_user:
            await query.edit_message_text("❌ Ошибка. Попробуйте позже.")
            return
        
        app_id = create_application(db_user['id'], specialty_id)
        
        if app_id:
            context.user_data['current_application_id'] = app_id
            
            await query.edit_message_text(
                f"✅ **Заявление успешно создано!**\n\n"
                f"Номер заявления: *{app_id}*\n\n"
                f"Теперь вам необходимо загрузить документы для рассмотрения.\n\n"
                f"Нажмите кнопку ниже, чтобы загрузить документы:",
                parse_mode='Markdown'
            )
            
            keyboard = [[InlineKeyboardButton("📎 Загрузить документы", callback_data="upload_docs")]]
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await query.edit_message_reply_markup(reply_markup)
        else:
            await query.edit_message_text("❌ Ошибка при создании заявления. Попробуйте позже.")

async def handle_document_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик загрузки документов"""
    if not context.user_data.get('uploading_doc'):
        return
    
    doc_type = context.user_data.get('doc_type')
    if not doc_type:
        return
    
    document = update.message.document
    photo = update.message.photo
    
    file_name = None
    if document:
        file_name = document.file_name
    elif photo:
        file_name = f"photo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
    else:
        await update.message.reply_text("❌ Пожалуйста, отправьте файл (изображение или PDF).")
        return
    
    user_id = update.effective_chat.id
    db_user = get_or_create_user(user_id)
    
    if not db_user:
        await update.message.reply_text("❌ Ошибка. Попробуйте позже.")
        return
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("""
        SELECT id FROM applications 
        WHERE user_id = %s AND status IN ('draft', 'submitted')
        ORDER BY created_at DESC LIMIT 1
    """, (db_user['id'],))
    app = cursor.fetchone()
    cursor.close()
    conn.close()
    
    if not app:
        await update.message.reply_text(
            "❌ У вас нет активных заявлений. Сначала выберите специальность в разделе 'Специальности'."
        )
        context.user_data.clear()
        return
    
    file_path = f"/uploads/{file_name}"
    save_document_info(app['id'], doc_type, file_name, file_path)
    
    doc_type_names = {
        'passport': 'паспорт',
        'diploma': 'аттестат',
        'snils': 'СНИЛС',
        'medical': 'медицинскую справку'
    }
    
    await update.message.reply_text(
        f"✅ **Документ успешно загружен!**\n\n"
        f"Тип: {doc_type_names.get(doc_type, 'документ')}\n"
        f"Файл: {file_name}\n\n"
        f"Вы можете продолжить загрузку других документов или вернуться в главное меню.",
        parse_mode='Markdown'
    )
    
    keyboard = [
        [InlineKeyboardButton("📎 Загрузить еще", callback_data="upload_docs")],
        [InlineKeyboardButton("🏠 В главное меню", callback_data="main_menu")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Что хотите сделать дальше?", reply_markup=reply_markup)
    
    context.user_data.clear()

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда помощи"""
    help_text = """
📖 **Помощь по работе с ботом**

**Основные команды:**
/start - Начать работу с ботом
/help - Показать это сообщение

**Для абитуриентов:**
• 📚 Специальности - просмотр всех специальностей
• 📝 Мои заявления - отслеживание статуса заявления
• 📄 Документы - информация о документах для поступления

**Для сотрудников (администраторов):**
• 📋 Список заявлений - просмотр и обработка заявлений
• 📊 Статистика - статистика приемной кампании

**По всем вопросам обращайтесь:**
📞 Приемная комиссия: 8 (42137) 2-xx-xx
📧 Email: priem@vmk.edu.ru
🌐 Сайт: vmk.edu.ru
"""
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик ошибок"""
    logger.error(f"Ошибка: {context.error}")
    
    if update and update.effective_message:
        await update.effective_message.reply_text(
            "❌ Произошла ошибка. Пожалуйста, попробуйте позже или обратитесь к администратору."
        )

# ==================== ЗАПУСК БОТА ====================

def main():
    """Основная функция запуска бота"""
    print("🚀 Запуск бота...")
    print(f"🤖 Токен: {BOT_TOKEN[:10]}... (скрыто)")
    
    # Настройка HTTPXRequest с увеличенными таймаутами для обхода блокировок
    custom_request = HTTPXRequest(
        connect_timeout=60.0,
        read_timeout=60.0,
        write_timeout=60.0,
        pool_timeout=60.0
    )
    
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .request(custom_request)
        .build()
    )
    
    # Регистрация обработчиков
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_menu))
    
    application.add_handler(CallbackQueryHandler(handle_callback, pattern="^(?!select_spec_).*"))
    application.add_handler(CallbackQueryHandler(handle_callback_specialty, pattern="^(select_spec_|cancel_application).*"))
    
    application.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, handle_document_upload))
    
    application.add_error_handler(error_handler)
    
    print("✅ Бот запущен и готов к работе!")
    print("📢 Откройте Telegram и напишите /start вашему боту")
    print("🛑 Нажмите Ctrl+C для остановки.")
    print("=" * 50)
    
    # Запуск с увеличенными таймаутами
    application.run_polling(
        allowed_updates=Update.ALL_TYPES,
        poll_interval=1.0,
        timeout=60
    )

if __name__ == '__main__':
    main()