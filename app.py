"""
دفتر الشكك - نظام إدارة حسابات العملاء
نسخة محسنة ومحدثة تدعم الوضوح العالي (High DPI) وتضمين إصلاحات تخطيط الواجهة (Layout Fixes).
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sqlite3
import sys
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

# ----------------------------------------------------------------------------
# حل مشكلة البكسلة والتغبيش على شاشات الويندوز (High DPI Awareness)
# لازم يتم استدعاؤها قبل إنشاء أي نافذة Tk حتى تعمل بشكل صحيح.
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
    """جلب المسار الصحيح للملفات المدمجة سواء عند التشغيل كـ Script أو كـ EXE عبر PyInstaller.

    ملاحظة مهمة: لا نعتمد على مجلد العمل الحالي (current working directory / '.')
    لأنه يتغيّر حسب طريقة تشغيل البرنامج (سطر أوامر، اختصار، IDE...)، بل نعتمد دائماً
    على مجلد الملف نفسه (__file__) عند التشغيل كـ Script، أو مجلد الملفات المؤقتة
    الذي ينشئه PyInstaller (_MEIPASS) عند التشغيل كـ EXE. هذا هو السبب الشائع وراء
    عدم ظهور الأيقونة (favicon.ico) رغم وجود الملف فعلياً بجانب السكربت."""
    try:
        base_path = sys._MEIPASS  # type: ignore[attr-defined]
    except Exception:
        base_path = os.path.dirname(os.path.abspath(__file__))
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
# طبقة الواجهة (UI Layer)
# ----------------------------------------------------------------------------
class LedgerApp:
    """
    ملاحظات على إعادة الهيكلة:
    - كل التخطيط الأساسي (grid) يعتمد على rowconfigure/columnconfigure بأوزان (weight)
      بدل الأبعاد الثابتة، فتتمدد اللوحات مع تغيير حجم النافذة أو الشاشة.
    - عرض أعمدة Treeview يُحسب فعلياً من عرض الخط (font.measure) لنص العنوان وأطول
      قيمة متوقعة، فلا يمكن أبداً أن يُقصّ نص العنوان (Heading) بعد اليوم.
    - عامل تحجيم DPI الحقيقي للشاشة يُكتشف ويُمرَّر لِـ Tk صراحة (tk scaling)، فلا
      تتعارض واجهة Tk مع نسبة تكبير الشاشة في ويندوز (100%/125%/150%/...الخ).
    - الألوان والخطوط والحشوات (padding) كلها معرّفة عبر ttk.Style بأنماط مسمّاة،
      بدل bg/fg المباشرة، فتضمن اتساق المظهر وسهولة التبديل بين الحالات (نشط/غير نشط).
    """

    FONT_FAMILY = "Tahoma"
    FONT_REGULAR = (FONT_FAMILY, 10)
    FONT_BOLD = (FONT_FAMILY, 10, "bold")
    FONT_HEADER = (FONT_FAMILY, 12, "bold")
    FONT_TITLE = (FONT_FAMILY, 14, "bold")

    COLOR_BG = "#f4f6f9"
    COLOR_PANEL_BG = "#ffffff"
    COLOR_PRIMARY = "#1e88e5"
    COLOR_PRIMARY_DARK = "#1565c0"
    COLOR_DARK = "#37474f"
    COLOR_SUCCESS = "#2e7d32"
    COLOR_SUCCESS_DARK = "#1b5e20"
    COLOR_DANGER = "#c62828"
    COLOR_DANGER_DARK = "#8e0000"
    COLOR_INFO = "#00796b"
    COLOR_INFO_DARK = "#004d40"
    COLOR_HEADER_BG = "#e3e7ea"
    COLOR_SELECTED_BG = "#e3f2fd"
    COLOR_MUTED = "#555555"

    def __init__(self, root: tk.Tk, db: DatabaseManager) -> None:
        self.root = root
        self.db = db
        self.selected_customer_id: Optional[int] = None
        self.current_trans_type: str = WITHDRAW
        self.filter_date_from: str = ""
        self.filter_date_to: str = ""

        # يجب اكتشاف عامل التحجيم الفعلي فور توفر جذر Tk، قبل بناء أي عنصر واجهة.
        self.scaling = self._configure_dpi_scaling()

        self.root.title("دفتر الشكك - نظام إدارة حسابات العملاء")
        self.root.configure(bg=self.COLOR_BG)
        self.root.geometry(f"{self._sp(1280)}x{self._sp(760)}")
        self.root.minsize(self._sp(1040), self._sp(640))

        self._load_app_icon()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._setup_style()

        # الجذر نفسه شبكة (grid) مرنة: صف البانر وصف إضافة العميل ثابتا الارتفاع،
        # وصف الحاوية الرئيسية هو الذي يتمدد مع النافذة.
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        self._build_banner()
        self._build_add_customer_frame()
        self._build_main_container()
        self.load_customers()

    # ---------------- أيقونة البرنامج ----------------
    def _load_app_icon(self) -> None:
        """يحاول ضبط أيقونة النافذة/شريط المهام بأكثر من طريقة، ويطبع سبباً واضحاً في
        الطرفية (console) عند الفشل بدل الفشل الصامت الذي كان يخفي المشكلة تماماً."""
        icon_full_path = resource_path(ICON_PATH)

        if not os.path.exists(icon_full_path):
            print(
                f"[تنبيه الأيقونة] لم يتم العثور على الملف: {icon_full_path}\n"
                f"  تأكد أن '{ICON_PATH}' موجود بجانب ملف app.py نفسه "
                f"(أو أنه مضمَّن عبر PyInstaller باستخدام --add-data)."
            )
            return

        # الطريقة الأولى: iconbitmap تدعم .ico مباشرة وهي الأنسب على ويندوز.
        try:
            self.root.iconbitmap(icon_full_path)
            return
        except Exception as exc:
            print(f"[تنبيه الأيقونة] فشلت iconbitmap('{icon_full_path}'): {exc}")

        # الطريقة الثانية (احتياطية): iconphoto تعمل عبر المنصات المختلفة، وتقبل
        # ملفات .ico على أغلب بنى Tk الحديثة التي تدعم فك ترميزها كصورة.
        try:
            icon_image = tk.PhotoImage(file=icon_full_path)
            self.root.iconphoto(True, icon_image)
            self._icon_image_ref = icon_image  # منع جمع القمامة (garbage collection) للصورة
        except Exception as exc:
            print(f"[تنبيه الأيقونة] فشلت أيضاً iconphoto('{icon_full_path}'): {exc}")

    # ---------------- الوضوح العالي (DPI) ----------------
    def _configure_dpi_scaling(self) -> float:
        """لا نفرض مقياس Tk يدوياً هنا. بمجرد تفعيل DPI Awareness عبر ctypes في بداية
        الملف (قبل إنشاء Tk())، فإن Tk الحديث (8.6.10+) يكتشف DPI الشاشة الفعلي
        ويضبط ترجمة نقاط الخط إلى بيكسلات تلقائياً وبشكل صحيح. فرض 'tk scaling' يدوياً
        هنا فوق ذلك يسبب تحجيماً مضاعفاً (double scaling): خطوط وأزرار أكبر من
        اللازم وتخطيط مقصوص أو متراكب. لذلك هذه الدالة توفَّر فقط كنقطة تحكم مستقبلية
        عند الحاجة الفعلية، ولا تُجري أي تعديل حالياً."""
        return 1.0

    def _sp(self, pixels: int) -> int:
        """قيمة بيكسل كما هي، بدون أي تحجيم يدوي إضافي (انظر ملاحظة _configure_dpi_scaling
        أعلاه). أُبقيت هذه الدالة لتقليل عدد المواضع التي قد تحتاج تعديلاً لاحقاً إذا
        احتجنا تحجيماً يدوياً محسوباً بعناية لحالة معينة."""
        return pixels

    # ---------------- الأنماط (ttk.Style) ----------------
    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        pad_btn = (self._sp(12), self._sp(7))
        pad_entry = self._sp(4)

        # الخلفيات العامة
        style.configure("TFrame", background=self.COLOR_BG)
        style.configure("App.TFrame", background=self.COLOR_BG)
        style.configure("Panel.TFrame", background=self.COLOR_PANEL_BG)
        style.configure("TLabel", background=self.COLOR_BG, font=self.FONT_REGULAR, foreground="#222222")
        style.configure("TLabelframe", background=self.COLOR_BG, bordercolor="#c9ced4")
        style.configure(
            "TLabelframe.Label", background=self.COLOR_BG, font=self.FONT_BOLD, foreground=self.COLOR_DARK
        )
        style.configure("TEntry", font=self.FONT_REGULAR, padding=pad_entry)
        style.configure("TCombobox", font=self.FONT_REGULAR, padding=pad_entry)

        # جدول البيانات (Treeview) - ارتفاع الصف يُشتق من مقاييس الخط الفعلية حتى
        # يتمدد تلقائياً إذا تغيّر حجم الخط أو مقياس الشاشة.
        row_font_metrics = tkfont.Font(font=self.FONT_REGULAR).metrics("linespace")
        self.tree_row_height = row_font_metrics + self._sp(16)
        style.configure(
            "Treeview",
            font=self.FONT_REGULAR,
            rowheight=self.tree_row_height,
            background="white",
            fieldbackground="white",
            foreground="#222222",
            borderwidth=1,
            relief="solid",
        )
        style.configure(
            "Treeview.Heading",
            font=self.FONT_BOLD,
            background=self.COLOR_HEADER_BG,
            foreground="#222222",
            relief="flat",
            padding=(self._sp(6), self._sp(8)),
        )
        style.map("Treeview.Heading", background=[("active", "#d3d9de")])
        style.map(
            "Treeview",
            background=[("selected", self.COLOR_PRIMARY)],
            foreground=[("selected", "white")],
        )

        # أزرار ملوّنة بالمعنى (Success / Danger / Info / Primary)
        def _button_style(name: str, bg: str, active_bg: str, fg: str = "white", font=self.FONT_BOLD) -> None:
            style.configure(name, font=font, background=bg, foreground=fg, padding=pad_btn, borderwidth=0)
            style.map(name, background=[("active", active_bg), ("disabled", "#bdbdbd")])

        _button_style("Primary.TButton", self.COLOR_PRIMARY, self.COLOR_PRIMARY_DARK)
        _button_style("Success.TButton", self.COLOR_SUCCESS, self.COLOR_SUCCESS_DARK)
        _button_style("Danger.TButton", self.COLOR_DANGER, self.COLOR_DANGER_DARK)
        _button_style("Info.TButton", self.COLOR_INFO, self.COLOR_INFO_DARK)
        style.configure("Default.TButton", font=self.FONT_REGULAR, padding=pad_btn)

        # أزرار المفتاح (سحب / سداد)
        _button_style("ToggleActiveWithdraw.TButton", self.COLOR_DANGER, self.COLOR_DANGER_DARK)
        _button_style("ToggleActivePayment.TButton", self.COLOR_SUCCESS, self.COLOR_SUCCESS_DARK)
        style.configure(
            "ToggleInactive.TButton",
            font=self.FONT_REGULAR,
            background="#e0e0e0",
            foreground=self.COLOR_MUTED,
            padding=pad_btn,
            borderwidth=0,
        )
        style.map("ToggleInactive.TButton", background=[("active", "#d0d0d0")])
        style.configure("ToggleBox.TFrame", background="#bdbdbd")

        # شريط البانر العلوي
        style.configure("Banner.TFrame", background=self.COLOR_PRIMARY)
        style.configure(
            "BannerTitle.TLabel", background=self.COLOR_PRIMARY, foreground="white", font=self.FONT_TITLE
        )
        style.configure(
            "BannerInfo.TLabel", background=self.COLOR_PRIMARY, foreground="#fffde7", font=self.FONT_HEADER
        )
        style.configure(
            "Banner.TButton",
            font=self.FONT_REGULAR,
            background="white",
            foreground=self.COLOR_PRIMARY_DARK,
            padding=(self._sp(10), self._sp(6)),
            borderwidth=0,
        )
        style.map("Banner.TButton", background=[("active", "#e3f2fd")])

        # ترويسة العميل المحدد
        style.configure(
            "SelectedCustNeutral.TLabel",
            background=self.COLOR_SELECTED_BG,
            foreground=self.COLOR_MUTED,
            font=self.FONT_HEADER,
            padding=self._sp(8),
            anchor="center",
        )
        style.configure(
            "SelectedCustDebt.TLabel",
            background=self.COLOR_SELECTED_BG,
            foreground="#d32f2f",
            font=self.FONT_HEADER,
            padding=self._sp(8),
            anchor="center",
        )
        style.configure(
            "SelectedCustClear.TLabel",
            background=self.COLOR_SELECTED_BG,
            foreground=self.COLOR_SUCCESS,
            font=self.FONT_HEADER,
            padding=self._sp(8),
            anchor="center",
        )

    # ---------------- قياس النصوص لأعمدة الجدول ----------------
    def _measure_column_width(self, heading: str, sample: str = "", extra_padding: int = 26) -> int:
        """يحسب أقل عرض ممكن للعمود بحيث لا يُقصّ نص العنوان (bold) ولا أطول قيمة
        متوقعة (regular)، مضافاً إليه هامش أمان. هذا هو الحل الجذري لمشكلة القصّ."""
        heading_font = tkfont.Font(font=self.FONT_BOLD)
        value_font = tkfont.Font(font=self.FONT_REGULAR)
        width = max(heading_font.measure(heading), value_font.measure(sample))
        return width + self._sp(extra_padding)

    def _build_treeview(self, parent: tk.Widget, columns_config: list[dict]) -> ttk.Treeview:
        """ينشئ Treeview مع أشرطة تمرير أفقية وعمودية داخل إطار شبكي (grid) يتمدد مع
        حاويته. عرض كل عمود (minwidth) محسوب من محتواه الفعلي، وأعمدة النصوص الطويلة
        فقط هي التي تُعلَّم stretch=True لتمتص المساحة الزائدة عند تكبير النافذة."""
        columns = [c["id"] for c in columns_config]
        tree = ttk.Treeview(parent, columns=columns, show="headings", height=10)

        for col in columns_config:
            col_width = self._measure_column_width(col["heading"], col.get("sample", ""))
            tree.heading(col["id"], text=col["heading"], anchor=col["anchor"])
            tree.column(
                col["id"],
                width=col_width,
                minwidth=col_width,
                anchor=col["anchor"],
                stretch=col.get("stretch", False),
            )

        vsb = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(parent, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        return tree

    # ---------------- بناء الواجهة ----------------
    def _build_banner(self) -> None:
        banner = ttk.Frame(self.root, style="Banner.TFrame", padding=(self._sp(15), self._sp(10)))
        banner.grid(row=0, column=0, sticky="ew")

        ttk.Label(
            banner, text="📒 دفتر الشكك الإلكتروني", style="BannerTitle.TLabel"
        ).pack(side="right", padx=self._sp(15))

        self.lbl_total_market_debt = ttk.Label(
            banner, text="إجمالي ديون المحل (الكل): 0.00 ج.م", style="BannerInfo.TLabel"
        )
        self.lbl_total_market_debt.pack(side="left", padx=self._sp(15))

        ttk.Button(
            banner, text="💾 نسخ احتياطي", style="Banner.TButton", command=self.backup_database
        ).pack(side="left", padx=5)
        ttk.Button(
            banner, text="♻️ استعادة", style="Banner.TButton", command=self.restore_database
        ).pack(side="left", padx=5)

    def _build_add_customer_frame(self) -> None:
        frame = ttk.Labelframe(self.root, text=" إضافة عميل جديد ", padding=(self._sp(10), self._sp(6)))
        frame.grid(row=1, column=0, sticky="ew", padx=self._sp(10), pady=self._sp(5))

        ttk.Label(frame, text="اسم العميل:").pack(side="right", padx=2)
        self.entry_cust_name = ttk.Entry(frame, width=22, justify="right")
        self.entry_cust_name.pack(side="right", padx=5)

        ttk.Label(frame, text="رقم الهاتف:").pack(side="right", padx=(15, 2))
        self.entry_cust_phone = ttk.Entry(frame, width=16, justify="right")
        self.entry_cust_phone.pack(side="right", padx=5)

        ttk.Button(
            frame, text="➕ إضافة العميل", style="Success.TButton", command=self.add_customer
        ).pack(side="right", padx=15)

        self.entry_cust_name.bind("<Return>", lambda e: self.add_customer())

    def _build_main_container(self) -> None:
        container = ttk.Frame(self.root, style="App.TFrame")
        container.grid(row=2, column=0, sticky="nsew", padx=self._sp(10), pady=self._sp(5))
        container.rowconfigure(0, weight=1)
        # عمود الحركات (الأساسي) يأخذ أكبر نصيب من المساحة الإضافية، وعمود العملاء
        # يحتفظ بحد أدنى معقول (minsize) حتى لا ينضغط ويُخفي محتواه عند التصغير.
        container.columnconfigure(0, weight=5)
        container.columnconfigure(1, weight=2, minsize=self._sp(340))

        self._build_transactions_panel(container)
        self._build_customers_panel(container)

    def _build_customers_panel(self, parent: tk.Widget) -> None:
        panel = ttk.Labelframe(parent, text=" قائمة العملاء ", padding=self._sp(8))
        panel.grid(row=0, column=1, sticky="nsew", padx=(self._sp(5), 0))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(1, weight=1)

        search_frame = ttk.Frame(panel)
        search_frame.grid(row=0, column=0, sticky="ew", pady=(0, self._sp(5)))
        search_frame.columnconfigure(0, weight=1)

        self.entry_search = ttk.Entry(search_frame, justify="right")
        self.entry_search.grid(row=0, column=0, sticky="ew", padx=(0, self._sp(5)))
        self.entry_search.bind("<KeyRelease>", lambda e: self.load_customers(self.entry_search.get().strip()))

        ttk.Label(search_frame, text="🔍 بحث بالاسم:").grid(row=0, column=1, sticky="e")

        tree_frame = ttk.Frame(panel)
        tree_frame.grid(row=1, column=0, sticky="nsew")

        cols_config = [
            {"id": "ID", "heading": "ID", "sample": "99999", "anchor": "center", "stretch": False},
            {
                "id": "اسم العميل",
                "heading": "اسم العميل",
                "sample": "عبدالرحمن محمد الأحمد",
                "anchor": "e",
                "stretch": True,
            },
            {"id": "الهاتف", "heading": "الهاتف", "sample": "01012345678", "anchor": "center", "stretch": False},
            {
                "id": "الرصيد المتبقي",
                "heading": "الرصيد المتبقي",
                "sample": "999,999.99",
                "anchor": "center",
                "stretch": False,
            },
        ]
        self.tree_cust = self._build_treeview(tree_frame, cols_config)
        self.tree_cust.bind("<<TreeviewSelect>>", self.on_customer_select)

        ttk.Button(
            panel,
            text="🗑️ شطب العميل نهائياً (إغلاق الحساب)",
            style="Danger.TButton",
            command=self.delete_customer,
        ).grid(row=2, column=0, sticky="ew", pady=(self._sp(8), 0))

    def _build_transactions_panel(self, parent: tk.Widget) -> None:
        panel = ttk.Labelframe(parent, text=" سجل الحركات والمعاملات ", padding=self._sp(8))
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, self._sp(5)))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=1)

        self.lbl_selected_cust = ttk.Label(
            panel, text="لم يتم تحديد أي عميل", style="SelectedCustNeutral.TLabel"
        )
        self.lbl_selected_cust.grid(row=0, column=0, sticky="ew", pady=(0, self._sp(8)))

        filter_frame = ttk.Frame(panel)
        filter_frame.grid(row=1, column=0, sticky="ew", pady=(0, self._sp(5)))
        filter_frame.columnconfigure(0, weight=1)

        ttk.Button(
            filter_frame,
            text="🌐 تصدير كشف حساب (HTML / طباعة PDF)",
            style="Info.TButton",
            command=self.export_statement_html,
        ).grid(row=0, column=0, sticky="w")

        filter_right = ttk.Frame(filter_frame)
        filter_right.grid(row=0, column=1, sticky="e")

        ttk.Label(filter_right, text="📅 تصفية الفترة:", font=self.FONT_BOLD).pack(side="right", padx=(10, 2))
        self.combo_date_filter = ttk.Combobox(
            filter_right,
            values=["جميع التواريخ", "اليوم", "أمس", "آخر 7 أيام", "هذا الشهر", "الشهر الماضي", "هذه السنة"],
            state="readonly",
            font=self.FONT_REGULAR,
            width=14,
        )
        self.combo_date_filter.current(0)
        self.combo_date_filter.pack(side="right", padx=5)
        self.combo_date_filter.bind("<<ComboboxSelected>>", self.on_date_filter_change)

        tree_frame = ttk.Frame(panel)
        tree_frame.grid(row=2, column=0, sticky="nsew")

        cols_config = [
            {"id": "م", "heading": "م", "sample": "999", "anchor": "center", "stretch": False},
            {"id": "نوع الحركة", "heading": "نوع الحركة", "sample": "سداد", "anchor": "center", "stretch": False},
            {
                "id": "المبلغ (ج.م)",
                "heading": "المبلغ (ج.م)",
                "sample": "999,999.99",
                "anchor": "center",
                "stretch": False,
            },
            {
                "id": "رقم الفاتورة",
                "heading": "رقم الفاتورة",
                "sample": "INV-000000",
                "anchor": "center",
                "stretch": False,
            },
            {
                "id": "ملاحظات / البضاعة",
                "heading": "ملاحظات / البضاعة",
                "sample": "ملاحظات تفصيلية طويلة عن الصنف والبضاعة المطلوبة",
                "anchor": "e",
                "stretch": True,
            },
            {
                "id": "التاريخ والوقت",
                "heading": "التاريخ والوقت",
                "sample": "9999-99-99 99:99",
                "anchor": "center",
                "stretch": False,
            },
        ]
        self.tree_trans = self._build_treeview(tree_frame, cols_config)

        self._build_add_transaction_frame(panel)

    def _build_add_transaction_frame(self, parent: tk.Widget) -> None:
        frame = ttk.Labelframe(parent, text=" تسجيل حركة جديدة للعميل المحدد ", padding=self._sp(6))
        frame.grid(row=3, column=0, sticky="ew", pady=(self._sp(8), 0))
        frame.columnconfigure(0, weight=1)

        row1 = ttk.Frame(frame)
        row1.grid(row=0, column=0, sticky="ew", pady=2)

        ttk.Button(
            row1, text="💾 حفظ الحركة", style="Primary.TButton", command=self.add_transaction
        ).pack(side="left", padx=5)

        self.entry_invoice = ttk.Entry(row1, width=12, justify="right")
        self.entry_invoice.pack(side="left", padx=5)
        ttk.Label(row1, text="رقم الفاتورة:").pack(side="left")

        self.entry_amount = ttk.Entry(row1, width=10, justify="right")
        self.entry_amount.pack(side="left", padx=5)
        self.entry_amount.bind("<Return>", lambda e: self.add_transaction())
        ttk.Label(row1, text="المبلغ:").pack(side="left")

        ttk.Label(row1, text="نوع الحركة:").pack(side="left", padx=(10, 2))

        toggle_frame = ttk.Frame(row1, style="ToggleBox.TFrame", relief="solid", borderwidth=1)
        toggle_frame.pack(side="left", padx=5)

        self.btn_withdraw = ttk.Button(
            toggle_frame, text="🔴 سحب", style="ToggleInactive.TButton",
            command=lambda: self.set_transaction_type(WITHDRAW),
        )
        self.btn_withdraw.pack(side="left")

        self.btn_payment = ttk.Button(
            toggle_frame, text="🟢 سداد", style="ToggleInactive.TButton",
            command=lambda: self.set_transaction_type(PAYMENT),
        )
        self.btn_payment.pack(side="left")

        self.update_toggle_ui()

        row2 = ttk.Frame(frame)
        row2.grid(row=1, column=0, sticky="ew", pady=2)
        row2.columnconfigure(0, weight=1)

        self.entry_notes = ttk.Entry(row2, justify="right")
        self.entry_notes.grid(row=0, column=0, sticky="ew", padx=(5, 5))
        ttk.Label(row2, text="ملاحظات / التفاصيل:").grid(row=0, column=1, sticky="e", padx=5)

    def set_transaction_type(self, trans_type: str) -> None:
        self.current_trans_type = trans_type
        self.update_toggle_ui()

    def update_toggle_ui(self) -> None:
        if self.current_trans_type == WITHDRAW:
            self.btn_withdraw.configure(style="ToggleActiveWithdraw.TButton")
            self.btn_payment.configure(style="ToggleInactive.TButton")
        else:
            self.btn_withdraw.configure(style="ToggleInactive.TButton")
            self.btn_payment.configure(style="ToggleActivePayment.TButton")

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
            self.lbl_selected_cust.configure(text="لم يتم تحديد أي عميل", style="SelectedCustNeutral.TLabel")
            self.clear_transactions_tree()
            return

        values = self.tree_cust.item(selected)["values"]
        self.selected_customer_id = int(values[0])
        name = values[1]
        balance = self.db.get_customer_balance(self.selected_customer_id)

        self.lbl_selected_cust.configure(
            text=f"العميل الحالي: {name}  |  الرصيد المتبقي: {balance:,.2f} ج.م",
            style="SelectedCustDebt.TLabel" if balance > 0 else "SelectedCustClear.TLabel",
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
        self.lbl_selected_cust.configure(text="لم يتم تحديد أي عميل", style="SelectedCustNeutral.TLabel")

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
            self.lbl_selected_cust.configure(text="لم يتم تحديد أي عميل", style="SelectedCustNeutral.TLabel")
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
