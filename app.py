"""
دفتر الشكك - نظام إدارة حسابات العملاء
نسخة محسنة ومحدثة متجاوبة بالكامل (Fully Responsive) تدعم الوضوح العالي (High DPI) وتكبير وتصغير الشاشة بدون تقطيع.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sqlite3
import sys
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

# ----------------------------------------------------------------------------
# حل مشكلة البكسلة والتغبيش على شاشات الويندوز (High DPI Awareness)
# ----------------------------------------------------------------------------
if sys.platform.startswith("win"):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

DB_PATH = "customers_ledger_v2.db"
ICON_PATH = "favicon.ico"
WITHDRAW = "سحب"
PAYMENT = "سداد"

def resource_path(relative_path: str) -> str:
    """جلب المسار الصحيح للملفات المدمجة سواء عند التشغيل كـ Script أو كـ EXE عبر PyInstaller"""
    try:
        base_path = sys._MEIPASS  # type: ignore[attr-defined]
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

# ----------------------------------------------------------------------------
# طبقة النماذج (Models)
# ----------------------------------------------------------------------------
@dataclass
class Customer:
    id: int
    name: str
    phone: str
    balance: float = 0.0

@dataclass
class Transaction:
    id: int
    trans_type: str
    amount: float
    invoice_no: Optional[str]
    notes: Optional[str]
    date: str

# ----------------------------------------------------------------------------
# طبقة قاعدة البيانات (Database Layer)
# ----------------------------------------------------------------------------
class DatabaseManager:
    """يعزل كل التعامل مع SQLite في مكان واحد، مع أمان المعاملات (transactions)."""

    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._init_schema()

    def _init_schema(self) -> None:
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    phone TEXT
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    customer_id INTEGER NOT NULL,
                    trans_type TEXT NOT NULL,
                    amount REAL NOT NULL,
                    invoice_no TEXT,
                    notes TEXT,
                    date TEXT NOT NULL,
                    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trans_customer ON transactions(customer_id)"
            )

    def close(self) -> None:
        self.conn.close()

    # ---------- عملاء ----------
    def add_customer(self, name: str, phone: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO customers (name, phone) VALUES (?, ?)", (name, phone)
            )

    def delete_customer(self, customer_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))

    def get_customers(self, search_term: str = "") -> list[Customer]:
        cursor = self.conn.execute(
            """
            SELECT c.id, c.name, c.phone,
                   COALESCE(SUM(CASE WHEN t.trans_type = ? THEN t.amount ELSE -t.amount END), 0) AS balance
            FROM customers c
            LEFT JOIN transactions t ON c.id = t.customer_id
            WHERE c.name LIKE ?
            GROUP BY c.id
            ORDER BY c.id DESC
            """,
            (WITHDRAW, f"%{search_term}%"),
        )
        return [Customer(*row) for row in cursor.fetchall()]

    def get_customer_balance(self, customer_id: int) -> float:
        cursor = self.conn.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN trans_type = ? THEN amount ELSE -amount END), 0)
            FROM transactions WHERE customer_id = ?
            """,
            (WITHDRAW, customer_id),
        )
        return cursor.fetchone()[0]

    def get_total_market_debt(self) -> float:
        cursor = self.conn.execute(
            """
            SELECT COALESCE(SUM(CASE WHEN trans_type = ? THEN amount ELSE -amount END), 0)
            FROM transactions
            """,
            (WITHDRAW,),
        )
        return cursor.fetchone()[0]

    # ---------- حركات ----------
    def add_transaction(
        self,
        customer_id: int,
        trans_type: str,
        amount: float,
        invoice_no: str,
        notes: str,
    ) -> None:
        date_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO transactions (customer_id, trans_type, amount, invoice_no, notes, date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (customer_id, trans_type, amount, invoice_no, notes, date_str),
            )

    def get_transactions(
        self, customer_id: int, date_from: str = "", date_to: str = ""
    ) -> list[Transaction]:
        query = (
            "SELECT id, trans_type, amount, invoice_no, notes, date "
            "FROM transactions WHERE customer_id = ?"
        )
        params: list = [customer_id]
        if date_from:
            query += " AND date >= ?"
            params.append(date_from)
        if date_to:
            query += " AND date <= ?"
            params.append(date_to + " 23:59")
        query += " ORDER BY id ASC"
        cursor = self.conn.execute(query, params)
        return [Transaction(*row) for row in cursor.fetchall()]

    # ---------- نسخ احتياطي ----------
    def backup_to(self, dest_path: str) -> None:
        self.conn.commit()
        shutil.copy(self.db_path, dest_path)

    def restore_from(self, src_path: str) -> None:
        self.conn.close()
        shutil.copy(src_path, self.db_path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute("PRAGMA foreign_keys = ON")

# ----------------------------------------------------------------------------
# طبقة الواجهة المتجاوبة (Responsive UI Layer)
# ----------------------------------------------------------------------------
class LedgerApp:
    FONT_REGULAR = ("Tahoma", 10)
    FONT_BOLD = ("Tahoma", 10, "bold")
    FONT_HEADER = ("Tahoma", 12, "bold")

    def __init__(self, root: tk.Tk, db: DatabaseManager) -> None:
        self.root = root
        self.db = db
        self.selected_customer_id: Optional[int] = None
        self.current_trans_type: str = WITHDRAW
        self.filter_date_from: str = ""
        self.filter_date_to: str = ""

        self.root.title("دفتر الشكك - نظام إدارة حسابات العملاء")
        self.root.geometry("1150x720")
        self.root.minsize(950, 600)  # تحديد أدنى بعد لمنع انكماش العناصر
        self.root.configure(bg="#f4f6f9")

        try:
            icon_full_path = resource_path(ICON_PATH)
            if os.path.exists(icon_full_path):
                self.root.iconbitmap(icon_full_path)
        except Exception:
            pass

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview.Heading", font=self.FONT_BOLD, background="#e0e0e0", foreground="#333333"
        )
        style.configure("Treeview", font=self.FONT_REGULAR, rowheight=28)

        self._build_banner()
        self._build_add_customer_frame()
        self._build_main_container()
        self.load_customers()

    # ---------------- بناء الواجهة ----------------
    def _build_banner(self) -> None:
        frame = tk.Frame(self.root, bg="#1e88e5", padx=10, pady=10)
        frame.pack(fill="x")

        tk.Label(
            frame, text="📒 دفتر الشكك الإلكتروني", font=("Tahoma", 14, "bold"),
            fg="white", bg="#1e88e5",
        ).pack(side="right", padx=15)

        self.lbl_total_market_debt = tk.Label(
            frame, text="إجمالي ديون المحل (الكل): 0.00 ج.م", font=("Tahoma", 12, "bold"),
            fg="#fffde7", bg="#1e88e5",
        )
        self.lbl_total_market_debt.pack(side="left", padx=15)

        tk.Button(
            frame, text="💾 نسخ احتياطي", font=self.FONT_REGULAR, command=self.backup_database
        ).pack(side="left", padx=5)
        tk.Button(
            frame, text="♻️ استعادة", font=self.FONT_REGULAR, command=self.restore_database
        ).pack(side="left", padx=5)

    def _build_add_customer_frame(self) -> None:
        frame = tk.LabelFrame(
            self.root, text=" إضافة عميل جديد ", font=self.FONT_BOLD, bg="#f4f6f9", padx=10, pady=5
        )
        frame.pack(fill="x", padx=10, pady=5)

        tk.Button(
            frame, text="➕ إضافة العميل", font=self.FONT_BOLD, bg="#2e7d32", fg="white",
            cursor="hand2", command=self.add_customer,
        ).pack(side="right", padx=(10, 5))

        self.entry_cust_phone = tk.Entry(frame, font=self.FONT_REGULAR, width=16, justify="right")
        self.entry_cust_phone.pack(side="right", padx=5)
        tk.Label(frame, text="رقم الهاتف:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="right", padx=2)

        self.entry_cust_name = tk.Entry(frame, font=self.FONT_REGULAR, justify="right")
        self.entry_cust_name.pack(side="right", fill="x", expand=True, padx=5)
        tk.Label(frame, text="اسم العميل:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="right", padx=2)

        self.entry_cust_name.bind("<Return>", lambda e: self.add_customer())

    def _build_main_container(self) -> None:
        container = tk.Frame(self.root, bg="#f4f6f9")
        container.pack(fill="both", expand=True, padx=10, pady=5)

        # PanedWindow لتوزيع المسافات ديناميكياً
        paned = ttk.PanedWindow(container, orient=tk.HORIZONTAL)
        paned.pack(fill="both", expand=True)

        # اللوحة اليسرى: سجل الحركات (تتأخذ المساحة الأكبر)
        trans_panel = self._build_transactions_panel(paned)
        paned.add(trans_panel, weight=3)

        # اللوحة اليمنى: قائمة العملاء
        cust_panel = self._build_customers_panel(paned)
        paned.add(cust_panel, weight=2)

    def _build_customers_panel(self, parent: tk.Widget) -> tk.Widget:
        panel = tk.LabelFrame(parent, text=" قائمة العملاء ", font=self.FONT_BOLD, bg="#f4f6f9", padx=8, pady=8)

        search_frame = tk.Frame(panel, bg="#f4f6f9")
        search_frame.pack(fill="x", pady=(0, 5))

        tk.Label(search_frame, text="🔍 بحث بالاسم:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="right", padx=(5, 2))
        self.entry_search = tk.Entry(search_frame, font=self.FONT_REGULAR, justify="right")
        self.entry_search.pack(side="right", fill="x", expand=True, padx=(0, 2))
        self.entry_search.bind("<KeyRelease>", lambda e: self.load_customers(self.entry_search.get().strip()))

        cols = ("ID", "اسم العميل", "الهاتف", "الرصيد المتبقي")
        self.tree_cust = ttk.Treeview(panel, columns=cols, show="headings")
        for col in cols:
            self.tree_cust.heading(col, text=col)

        # ضبط التمدد التلقائي للأعمدة
        self.tree_cust.column("ID", width=40, minwidth=35, stretch=False, anchor="center")
        self.tree_cust.column("اسم العميل", width=130, minwidth=100, stretch=True, anchor="e")
        self.tree_cust.column("الهاتف", width=100, minwidth=85, stretch=False, anchor="center")
        self.tree_cust.column("الرصيد المتبقي", width=115, minwidth=90, stretch=False, anchor="center")

        self.tree_cust.pack(fill="both", expand=True)
        self.tree_cust.bind("<<TreeviewSelect>>", self.on_customer_select)

        tk.Button(
            panel, text="🗑️ شطب العميل نهائياً (إغلاق الحساب)", font=self.FONT_BOLD,
            bg="#c62828", fg="white", cursor="hand2", command=self.delete_customer,
        ).pack(fill="x", pady=(8, 0))

        return panel

    def _build_transactions_panel(self, parent: tk.Widget) -> tk.Widget:
        panel = tk.LabelFrame(
            parent, text=" سجل الحركات والمعاملات ", font=self.FONT_BOLD, bg="#f4f6f9", padx=8, pady=8
        )

        self.lbl_selected_cust = tk.Label(
            panel, text="لم يتم تحديد أي عميل", font=self.FONT_HEADER, fg="#555555", bg="#e3f2fd", pady=6
        )
        self.lbl_selected_cust.pack(fill="x", pady=(0, 8))

        filter_frame = tk.Frame(panel, bg="#f4f6f9")
        filter_frame.pack(fill="x", pady=(0, 5))

        tk.Button(
            filter_frame, text="🌐 تصدير كشف حساب (HTML / طباعة PDF)", font=self.FONT_BOLD,
            bg="#00796b", fg="white", cursor="hand2", command=self.export_statement_html,
        ).pack(side="left", padx=5)

        self.combo_date_filter = ttk.Combobox(
            filter_frame,
            values=["جميع التواريخ", "اليوم", "أمس", "آخر 7 أيام", "هذا الشهر", "الشهر الماضي", "هذه السنة"],
            state="readonly",
            font=self.FONT_REGULAR,
            width=14,
        )
        self.combo_date_filter.current(0)
        self.combo_date_filter.pack(side="right", padx=5)
        self.combo_date_filter.bind("<<ComboboxSelected>>", self.on_date_filter_change)

        tk.Label(filter_frame, text="📅 تصفية الفترة:", font=self.FONT_BOLD, bg="#f4f6f9").pack(side="right", padx=(10, 2))

        cols = ("م", "نوع الحركة", "المبلغ (ج.م)", "رقم الفاتورة", "ملاحظات / البضاعة", "التاريخ والوقت")
        self.tree_trans = ttk.Treeview(panel, columns=cols, show="headings")
        for col in cols:
            self.tree_trans.heading(col, text=col)

        # ضبط التمدد التلقائي للأعمدة
        self.tree_trans.column("م", width=35, minwidth=30, stretch=False, anchor="center")
        self.tree_trans.column("نوع الحركة", width=80, minwidth=70, stretch=False, anchor="center")
        self.tree_trans.column("المبلغ (ج.م)", width=90, minwidth=80, stretch=False, anchor="center")
        self.tree_trans.column("رقم الفاتورة", width=90, minwidth=80, stretch=False, anchor="center")
        self.tree_trans.column("ملاحظات / البضاعة", width=180, minwidth=120, stretch=True, anchor="e")
        self.tree_trans.column("التاريخ والوقت", width=120, minwidth=100, stretch=False, anchor="center")

        self.tree_trans.pack(fill="both", expand=True)

        self._build_add_transaction_frame(panel)

        return panel

    def _build_add_transaction_frame(self, parent: tk.Widget) -> None:
        frame = tk.LabelFrame(
            parent, text=" تسجيل حركة جديدة للعميل المحدد ", font=self.FONT_BOLD, bg="#f4f6f9", padx=5, pady=5
        )
        frame.pack(fill="x", pady=(8, 0))

        row1 = tk.Frame(frame, bg="#f4f6f9")
        row1.pack(fill="x", pady=2)

        tk.Button(
            row1, text="💾 حفظ الحركة", font=self.FONT_BOLD, bg="#1565c0", fg="white",
            cursor="hand2", command=self.add_transaction,
        ).pack(side="left", padx=5)

        self.entry_invoice = tk.Entry(row1, font=self.FONT_REGULAR, width=10, justify="right")
        self.entry_invoice.pack(side="left", padx=5)
        tk.Label(row1, text="رقم الفاتورة:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="left")

        self.entry_amount = tk.Entry(row1, font=self.FONT_REGULAR, width=10, justify="right")
        self.entry_amount.pack(side="left", padx=5)
        self.entry_amount.bind("<Return>", lambda e: self.add_transaction())
        tk.Label(row1, text="المبلغ:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="left")

        tk.Label(row1, text="نوع الحركة:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="left", padx=(10, 2))

        toggle_frame = tk.Frame(row1, bg="#bdbdbd", bd=1, relief="solid")
        toggle_frame.pack(side="left", padx=5)

        self.btn_withdraw = tk.Button(
            toggle_frame, text="🔴 سحب", font=self.FONT_BOLD, bd=0, padx=12, pady=2,
            cursor="hand2", command=lambda: self.set_transaction_type(WITHDRAW)
        )
        self.btn_withdraw.pack(side="left")

        self.btn_payment = tk.Button(
            toggle_frame, text="🟢 سداد", font=self.FONT_BOLD, bd=0, padx=12, pady=2,
            cursor="hand2", command=lambda: self.set_transaction_type(PAYMENT)
        )
        self.btn_payment.pack(side="left")

        self.update_toggle_ui()

        row2 = tk.Frame(frame, bg="#f4f6f9")
        row2.pack(fill="x", pady=2)

        tk.Label(row2, text="ملاحظات / التفاصيل:", font=self.FONT_REGULAR, bg="#f4f6f9").pack(side="right", padx=5)
        self.entry_notes = tk.Entry(row2, font=self.FONT_REGULAR, justify="right")
        self.entry_notes.pack(side="right", fill="x", expand=True, padx=(5, 5))

    def set_transaction_type(self, trans_type: str) -> None:
        self.current_trans_type = trans_type
        self.update_toggle_ui()

    def update_toggle_ui(self) -> None:
        if self.current_trans_type == WITHDRAW:
            self.btn_withdraw.config(bg="#c62828", fg="white", activebackground="#b71c1c", activeforeground="white")
            self.btn_payment.config(bg="#e0e0e0", fg="#555555", activebackground="#d6d6d6", activeforeground="#333333")
        else:
            self.btn_withdraw.config(bg="#e0e0e0", fg="#555555", activebackground="#d6d6d6", activeforeground="#333333")
            self.btn_payment.config(bg="#2e7d32", fg="white", activebackground="#1b5e20", activeforeground="white")

    # ---------------- منطق العرض والتحديث ----------------
    def load_customers(self, search_term: str = "") -> None:
        for row in self.tree_cust.get_children():
            self.tree_cust.delete(row)
        for cust in self.db.get_customers(search_term):
            phone_display = cust.phone if (cust.phone and str(cust.phone).strip()) else "—"
            self.tree_cust.insert("", tk.END, values=(cust.id, cust.name, phone_display, f"{cust.balance:,.2f}"))
        self.refresh_total_debt()

    def refresh_total_debt(self) -> None:
        total = self.db.get_total_market_debt()
        self.lbl_total_market_debt.config(text=f"إجمالي ديون المحل (الكل): {total:,.2f} ج.م")

    def on_customer_select(self, _event=None) -> None:
        selected = self.tree_cust.selection()
        if not selected:
            self.selected_customer_id = None
            self.lbl_selected_cust.config(text="لم يتم تحديد أي عميل", fg="#555555")
            self.clear_transactions_tree()
            return

        values = self.tree_cust.item(selected)["values"]
        self.selected_customer_id = int(values[0])
        name = values[1]
        balance = self.db.get_customer_balance(self.selected_customer_id)

        self.lbl_selected_cust.config(
            text=f"العميل الحالي: {name}  |  الرصيد المتبقي: {balance:,.2f} ج.م",
            fg="#d32f2f" if balance > 0 else "#2e7d32",
        )
        self.load_transactions(self.filter_date_from, self.filter_date_to)

    def clear_transactions_tree(self) -> None:
        for row in self.tree_trans.get_children():
            self.tree_trans.delete(row)

    def load_transactions(self, date_from: str = "", date_to: str = "") -> None:
        self.clear_transactions_tree()
        if self.selected_customer_id is None:
            return
        rows = self.db.get_transactions(self.selected_customer_id, date_from, date_to)
        for t in rows:
            self.tree_trans.insert(
                "", tk.END,
                values=(t.id, t.trans_type, f"{t.amount:,.2f}", t.invoice_no or "—", t.notes or "—", t.date),
            )

    # ---------------- أحداث الأزرار ----------------
    def add_customer(self) -> None:
        name = self.entry_cust_name.get().strip()
        phone = self.entry_cust_phone.get().strip()

        if not name:
            messagebox.showwarning("تنبيه", "يرجى إدخال اسم العميل أولاً!")
            return
        if phone and not phone.replace("+", "").replace(" ", "").isdigit():
            messagebox.showwarning("تنبيه", "رقم الهاتف يجب أن يحتوي على أرقام فقط!")
            return

        try:
            self.db.add_customer(name, phone)
            messagebox.showinfo("نجاح", f"تمت إضافة العميل '{name}' بنجاح!")
            self.entry_cust_name.delete(0, tk.END)
            self.entry_cust_phone.delete(0, tk.END)
            self.load_customers()
        except sqlite3.IntegrityError:
            messagebox.showerror("خطأ", "اسم العميل هذا مسجل مسبقاً!")
        except sqlite3.Error as exc:
            messagebox.showerror("خطأ في قاعدة البيانات", str(exc))

    def add_transaction(self) -> None:
        if self.selected_customer_id is None:
            messagebox.showwarning("تنبيه", "يرجى اختيار عميل من القائمة أولاً لتسجيل الحركة!")
            return

        trans_type = self.current_trans_type
        amount_str = self.entry_amount.get().strip()
        invoice_no = self.entry_invoice.get().strip()
        notes = self.entry_notes.get().strip()

        if not amount_str:
            messagebox.showwarning("تنبيه", "يرجى كتابة المبلغ!")
            return
        try:
            amount = float(amount_str)
            if amount <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("خطأ في المبلغ", "يرجى إدخال قيمة رقمية صحيحة أكبر من الصفر!")
            return

        try:
            self.db.add_transaction(self.selected_customer_id, trans_type, amount, invoice_no, notes)
        except sqlite3.Error as exc:
            messagebox.showerror("خطأ في قاعدة البيانات", str(exc))
            return

        messagebox.showinfo("تم الحفظ", f"تم تسجيل حركة ({trans_type}) بنجاح!")
        self.entry_amount.delete(0, tk.END)
        self.entry_invoice.delete(0, tk.END)
        self.entry_notes.delete(0, tk.END)

        self.load_customers(self.entry_search.get().strip())
        self.on_customer_select()

    def delete_customer(self) -> None:
        selected = self.tree_cust.selection()
        if not selected or self.selected_customer_id is None:
            messagebox.showwarning("تنبيه", "يرجى تحديد العميل المراد شطبه!")
            return

        name = self.tree_cust.item(selected)["values"][1]
        balance = self.db.get_customer_balance(self.selected_customer_id)

        if balance != 0:
            messagebox.showerror(
                "لا يمكن الشطب",
                f"لا يمكن شطب العميل '{name}' لأن حسابه غير مصفى!\n\n"
                f"الرصيد الحالي: {balance:,.2f} ج.م\n"
                f"يجب تسديد الحساب بالكامل حتى يصبح الرصيد (0.00 ج.م).",
            )
            return

        if not messagebox.askyesno("تأكيد شطب العميل", f"هل أنت متأكد من شطب العميل '{name}' وإغلاق حسابه تماماً؟"):
            return

        try:
            self.db.delete_customer(self.selected_customer_id)
        except sqlite3.Error as exc:
            messagebox.showerror("خطأ في قاعدة البيانات", str(exc))
            return

        messagebox.showinfo("تم الشطب", "تم إغلاق حساب العميل وشطبه بنجاح!")
        self.selected_customer_id = None
        self.load_customers()
        self.clear_transactions_tree()
        self.lbl_selected_cust.config(text="لم يتم تحديد أي عميل", fg="#555555")

    def on_date_filter_change(self, _event=None) -> None:
        selected = self.combo_date_filter.get()
        now = datetime.now()
        today_str = now.strftime("%Y-%m-%d")

        if selected == "اليوم":
            self.filter_date_from = today_str
            self.filter_date_to = today_str
        elif selected == "أمس":
            yesterday_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
            self.filter_date_from = yesterday_str
            self.filter_date_to = yesterday_str
        elif selected == "آخر 7 أيام":
            seven_days_ago = (now - timedelta(days=6)).strftime("%Y-%m-%d")
            self.filter_date_from = seven_days_ago
            self.filter_date_to = today_str
        elif selected == "هذا الشهر":
            self.filter_date_from = now.strftime("%Y-%m-01")
            self.filter_date_to = today_str
        elif selected == "الشهر الماضي":
            first_of_this_month = now.replace(day=1)
            last_day_of_last_month = first_of_this_month - timedelta(days=1)
            first_day_of_last_month = last_day_of_last_month.replace(day=1)
            self.filter_date_from = first_day_of_last_month.strftime("%Y-%m-%d")
            self.filter_date_to = last_day_of_last_month.strftime("%Y-%m-%d")
        elif selected == "هذه السنة":
            self.filter_date_from = now.strftime("%Y-01-01")
            self.filter_date_to = today_str
        else:
            self.filter_date_from = ""
            self.filter_date_to = ""

        self.load_transactions(self.filter_date_from, self.filter_date_to)

    def export_statement_html(self) -> None:
        """تصدير كشف حساب احترافي بصيغة HTML مع تنسيقات Inline CSS كاملة"""
        if self.selected_customer_id is None:
            messagebox.showwarning("تنبيه", "يرجى اختيار عميل أولاً لتصدير كشف حسابه!")
            return

        cust_info = None
        for c in self.db.get_customers():
            if c.id == self.selected_customer_id:
                cust_info = c
                break

        if not cust_info:
            return

        cust_name = cust_info.name
        cust_phone = cust_info.phone if (cust_info.phone and str(cust_info.phone).strip()) else "غير مسجل"
        total_balance = self.db.get_customer_balance(self.selected_customer_id)

        rows = self.db.get_transactions(
            self.selected_customer_id,
            self.filter_date_from,
            self.filter_date_to,
        )

        total_withdraw = sum(t.amount for t in rows if t.trans_type == WITHDRAW)
        total_payment = sum(t.amount for t in rows if t.trans_type == PAYMENT)
        net_period = total_withdraw - total_payment

        filter_name = self.combo_date_filter.get()
        period_str = filter_name
        if self.filter_date_from or self.filter_date_to:
            period_str += f" ({self.filter_date_from or 'البداية'} إلى {self.filter_date_to or 'اليوم'})"

        safe_name = "".join(c for c in cust_name if c.isalnum() or c in (" ", "_", "-")).strip()
        default_filename = f"كشف_حساب_{safe_name}.html"

        path = filedialog.asksaveasfilename(
            defaultextension=".html",
            filetypes=[("ملفات HTML (*.html)", "*.html")],
            initialfile=default_filename,
        )
        if not path:
            return

        # توليد جدول الحركات للـ HTML
        table_rows_html = ""
        for idx, t in enumerate(rows, start=1):
            type_color = "#c62828" if t.trans_type == WITHDRAW else "#2e7d32"
            table_rows_html += f"""
            <tr style="background-color: {'#ffffff' if idx % 2 != 0 else '#f9f9f9'};">
                <td style="padding: 10px; border: 1px solid #ddd; text-align: center;">{idx}</td>
                <td style="padding: 10px; border: 1px solid #ddd; text-align: center;">{t.date}</td>
                <td style="padding: 10px; border: 1px solid #ddd; text-align: center; color: {type_color}; font-weight: bold;">{t.trans_type}</td>
                <td style="padding: 10px; border: 1px solid #ddd; text-align: center;">{t.invoice_no or '—'}</td>
                <td style="padding: 10px; border: 1px solid #ddd; text-align: right;">{t.notes or '—'}</td>
                <td style="padding: 10px; border: 1px solid #ddd; text-align: center; font-weight: bold;">{t.amount:,.2f} ج.م</td>
            </tr>
            """

        html_content = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="UTF-8">
    <title>كشف حساب - {cust_name}</title>
    <style>
        body {{ font-family: 'Tahoma', Arial, sans-serif; background-color: #f4f6f9; color: #333; margin: 0; padding: 20px; }}
        .container {{ max-width: 850px; margin: auto; background: #fff; padding: 30px; border-radius: 8px; box-shadow: 0 4px 10px rgba(0,0,0,0.1); }}
        .header {{ text-align: center; border-bottom: 2px solid #1e88e5; padding-bottom: 15px; margin-bottom: 20px; }}
        .header h1 {{ margin: 0; color: #1e88e5; font-size: 24px; }}
        .info-box {{ display: flex; justify-content: space-between; background: #e3f2fd; padding: 15px; border-radius: 6px; margin-bottom: 20px; }}
        .info-box div {{ font-size: 14px; line-height: 1.6; }}
        .summary-table {{ width: 100%; border-collapse: collapse; margin-bottom: 25px; }}
        .summary-table th, .summary-table td {{ border: 1px solid #bbdefb; padding: 10px; text-align: center; font-size: 14px; }}
        .summary-table th {{ background-color: #1e88e5; color: white; }}
        .trans-table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
        .trans-table th {{ background-color: #37474f; color: white; padding: 10px; border: 1px solid #37474f; font-size: 13px; text-align: center; }}
        .footer {{ text-align: center; margin-top: 30px; font-size: 12px; color: #777; border-top: 1px solid #eee; padding-top: 10px; }}
        @media print {{
            body {{ background: #fff; padding: 0; }}
            .container {{ box-shadow: none; padding: 0; }}
            .no-print {{ display: none; }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📒 دفتر الشكك الإلكتروني - كشف حساب عميل</h1>
        </div>

        <div class="info-box">
            <div>
                <strong>اسم العميل:</strong> {cust_name}<br>
                <strong>رقم الهاتف:</strong> {cust_phone}
            </div>
            <div>
                <strong>تاريخ الإصدار:</strong> {datetime.now().strftime("%Y-%m-%d %H:%M")}<br>
                <strong>الفترة المحددة:</strong> {period_str}
            </div>
        </div>

        <h3 style="color: #37474f; border-right: 4px solid #1e88e5; padding-right: 8px;">ملخص الحساب</h3>
        <table class="summary-table">
            <tr>
                <th>إجمالي المسحوبات (سحب)</th>
                <th>إجمالي المدفوعات (سداد)</th>
                <th>صافي حركة الفترة</th>
                <th>إجمالي الرصيد المستحق (النهائي)</th>
            </tr>
            <tr>
                <td style="color: #c62828; font-weight: bold;">{total_withdraw:,.2f} ج.م</td>
                <td style="color: #2e7d32; font-weight: bold;">{total_payment:,.2f} ج.م</td>
                <td>{net_period:,.2f} ج.م</td>
                <td style="color: {'#d32f2f' if total_balance > 0 else '#2e7d32'}; font-weight: bold; font-size: 16px;">{total_balance:,.2f} ج.م</td>
            </tr>
        </table>

        <h3 style="color: #37474f; border-right: 4px solid #37474f; padding-right: 8px;">تفاصيل الحركات</h3>
        <table class="trans-table">
            <thead>
                <tr>
                    <th>م</th>
                    <th>التاريخ والوقت</th>
                    <th>نوع الحركة</th>
                    <th>رقم الفاتورة</th>
                    <th>البيان / الملاحظات</th>
                    <th>المبلغ</th>
                </tr>
            </thead>
            <tbody>
                {table_rows_html if table_rows_html else '<tr><td colspan="6" style="text-align: center; padding: 15px; border: 1px solid #ddd;">لا توجد حركات مسجلة في هذه الفترة</td></tr>'}
            </tbody>
        </table>

        <div style="text-align: center; margin-top: 20px;" class="no-print">
            <button onclick="window.print();" style="background-color: #1e88e5; color: white; border: none; padding: 10px 25px; font-size: 15px; font-weight: bold; border-radius: 5px; cursor: pointer;">🖨️ طباعة التقرير / حفظ كـ PDF</button>
        </div>

        <div class="footer">
            تم استخراج هذا التقرير آلياً من نظام "دفتر الشكك" - جميع الحقوق محفوظة.
        </div>
    </div>
</body>
</html>
"""

        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(html_content)
            
            if messagebox.askyesno("تم التصدير بنجاح", f"تم حفظ كشف الحساب كملف HTML:\n{path}\n\nهل تريد فتح الملف الآن في المتصفح؟"):
                import webbrowser
                webbrowser.open(path)

        except OSError as exc:
            messagebox.showerror("خطأ", f"تعذر حفظ الملف: {exc}")

    def backup_database(self) -> None:
        default_name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        path = filedialog.asksaveasfilename(
            defaultextension=".db", filetypes=[("SQLite DB", "*.db")], initialfile=default_name
        )
        if not path:
            return
        try:
            self.db.backup_to(path)
            messagebox.showinfo("تم النسخ", f"تم إنشاء نسخة احتياطية في:\n{path}")
        except OSError as exc:
            messagebox.showerror("خطأ", f"تعذر إنشاء النسخة الاحتياطية: {exc}")

    def restore_database(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("SQLite DB", "*.db")])
        if not path:
            return
        if not messagebox.askyesno(
            "تأكيد الاستعادة",
            "سيتم استبدال قاعدة البيانات الحالية بالكامل بالنسخة المختارة. هل تريد المتابعة؟",
        ):
            return
        try:
            self.db.restore_from(path)
            self.selected_customer_id = None
            self.load_customers()
            self.clear_transactions_tree()
            self.lbl_selected_cust.config(text="لم يتم تحديد أي عميل", fg="#555555")
            messagebox.showinfo("تمت الاستعادة", "تم استعادة قاعدة البيانات بنجاح.")
        except OSError as exc:
            messagebox.showerror("خطأ", f"تعذرت عملية الاستعادة: {exc}")

    # ---------------- الإغلاق الآمن ----------------
    def on_close(self) -> None:
        self.db.close()
        self.root.destroy()

# ----------------------------------------------------------------------------
# نقطة التشغيل
# ----------------------------------------------------------------------------
def main() -> None:
    db = DatabaseManager(DB_PATH)
    root = tk.Tk()
    LedgerApp(root, db)
    root.mainloop()

if __name__ == "__main__":
    main()
