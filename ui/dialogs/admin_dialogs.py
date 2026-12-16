"""Dialogs for member management, blocking, and policy editing."""
from typing import Optional, Tuple
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QSpinBox, QCheckBox, QGroupBox,
    QFormLayout, QMessageBox, QTextEdit
)
from PySide6.QtCore import Qt

from database.models import Member, MemberResourcePolicy, GroupPolicy


class AddMemberDialog(QDialog):
    """Dialog to create a new LAN member account."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add New LAN Member")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("e.g. john_doe")
        form.addRow("Username *:", self.username_input)

        self.display_name_input = QLineEdit()
        self.display_name_input.setPlaceholderText("e.g. John Doe (Accounting)")
        form.addRow("Display Name:", self.display_name_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.Password)
        self.password_input.setPlaceholderText("At least 4 characters")
        form.addRow("Password *:", self.password_input)

        self.role_combo = QComboBox()
        self.role_combo.addItem("Member", 2)
        self.role_combo.addItem("Administrator", 1)
        form.addRow("Role:", self.role_combo)

        self.group_combo = QComboBox()
        self.group_combo.addItem("Members", 2)
        self.group_combo.addItem("Administrators", 1)
        self.group_combo.addItem("Guests", 3)
        self.group_combo.addItem("Restricted", 4)
        form.addRow("Policy Group:", self.group_combo)

        layout.addLayout(form)

        btn_box = QHBoxLayout()
        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton("Create Member")
        save_btn.setObjectName("primary_button")
        save_btn.clicked.connect(self._validate_and_accept)
        btn_box.addWidget(save_btn)

        layout.addLayout(btn_box)

    def _validate_and_accept(self):
        user = self.username_input.text().strip()
        pwd = self.password_input.text().strip()
        if not user or len(user) < 3:
            QMessageBox.warning(self, "Invalid Input", "Username must be at least 3 characters.")
            return
        if not pwd or len(pwd) < 4:
            QMessageBox.warning(self, "Invalid Input", "Password must be at least 4 characters.")
            return
        self.accept()

    def get_data(self) -> Tuple[str, str, str, int, int]:
        return (
            self.username_input.text().strip(),
            self.display_name_input.text().strip(),
            self.password_input.text().strip(),
            self.role_combo.currentData(),
            self.group_combo.currentData()
        )


class BlockMemberDialog(QDialog):
    """Dialog to configure temporary or permanent block for a member."""

    def __init__(self, username: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Block Member — {username}")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        info = QLabel(f"Configure application block for <b>{username}</b>.<br>"
                      f"<span style='color:#8b949e'>The user will be immediately rejected from chat, file transfer, and sessions.</span>")
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        form.setSpacing(10)

        self.type_combo = QComboBox()
        self.type_combo.addItem("Temporary Block", "TEMPORARY")
        self.type_combo.addItem("Permanent Block", "PERMANENT")
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Block Type:", self.type_combo)

        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(1, 43200) # up to 30 days
        self.duration_spin.setValue(30)
        self.duration_spin.setSuffix(" minutes")
        form.addRow("Duration:", self.duration_spin)

        self.reason_input = QLineEdit()
        self.reason_input.setPlaceholderText("Reason for block...")
        self.reason_input.setText("Administrative policy violation")
        form.addRow("Reason:", self.reason_input)

        layout.addLayout(form)

        btn_box = QHBoxLayout()
        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        confirm_btn = QPushButton("Confirm Block")
        confirm_btn.setObjectName("danger_button")
        confirm_btn.clicked.connect(self.accept)
        btn_box.addWidget(confirm_btn)

        layout.addLayout(btn_box)

    def _on_type_changed(self, idx: int):
        is_temp = (self.type_combo.currentData() == "TEMPORARY")
        self.duration_spin.setEnabled(is_temp)

    def get_data(self) -> Tuple[str, int, str]:
        return (
            self.type_combo.currentData(),
            self.duration_spin.value(),
            self.reason_input.text().strip()
        )


class PolicyEditDialog(QDialog):
    """Dialog to view and edit resource allocation policies."""

    def __init__(self, title: str, policy: MemberResourcePolicy, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Resource Policy — {title}")
        self.setMinimumWidth(440)
        self._policy = policy
        self.reset_requested = False

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        # Quotas Group
        quota_group = QGroupBox("Connections & Quotas")
        quota_form = QFormLayout(quota_group)

        self.max_conns_spin = QSpinBox()
        self.max_conns_spin.setRange(1, 100)
        self.max_conns_spin.setValue(policy.max_connections)
        quota_form.addRow("Max Concurrent Connections:", self.max_conns_spin)

        self.max_transfers_spin = QSpinBox()
        self.max_transfers_spin.setRange(1, 20)
        self.max_transfers_spin.setValue(policy.max_concurrent_transfers)
        quota_form.addRow("Max Concurrent Transfers:", self.max_transfers_spin)

        self.max_file_size_spin = QSpinBox()
        self.max_file_size_spin.setRange(1, 10240) # MB
        self.max_file_size_spin.setValue(max(1, int(policy.max_file_size / (1024 * 1024))))
        self.max_file_size_spin.setSuffix(" MB")
        quota_form.addRow("Max File Size:", self.max_file_size_spin)

        self.session_timeout_spin = QSpinBox()
        self.session_timeout_spin.setRange(60, 604800)
        self.session_timeout_spin.setValue(policy.session_timeout)
        self.session_timeout_spin.setSuffix(" sec")
        quota_form.addRow("Session Timeout:", self.session_timeout_spin)

        layout.addWidget(quota_group)

        # Permissions Group
        perm_group = QGroupBox("Service & Protocol Permissions")
        perm_layout = QVBoxLayout(perm_group)

        self.chk_chat = QCheckBox("Allow LAN Chat")
        self.chk_chat.setChecked(policy.allow_chat)
        perm_layout.addWidget(self.chk_chat)

        self.chk_file_send = QCheckBox("Allow File Sending")
        self.chk_file_send.setChecked(policy.allow_file_send)
        perm_layout.addWidget(self.chk_file_send)

        self.chk_file_recv = QCheckBox("Allow File Receiving")
        self.chk_file_recv.setChecked(policy.allow_file_receive)
        perm_layout.addWidget(self.chk_file_recv)

        self.chk_tcp_client = QCheckBox("Allow TCP Client Connection")
        self.chk_tcp_client.setChecked(policy.allow_tcp_client)
        perm_layout.addWidget(self.chk_tcp_client)

        self.chk_tcp_server = QCheckBox("Allow Hosting TCP Server")
        self.chk_tcp_server.setChecked(policy.allow_tcp_server)
        perm_layout.addWidget(self.chk_tcp_server)

        self.chk_udp = QCheckBox("Allow UDP Messaging")
        self.chk_udp.setChecked(policy.allow_udp)
        perm_layout.addWidget(self.chk_udp)

        layout.addWidget(perm_group)

        # Buttons
        btn_box = QHBoxLayout()

        reset_btn = QPushButton("Reset to Default")
        reset_btn.clicked.connect(self._on_reset)
        btn_box.addWidget(reset_btn)

        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton("Save Policy")
        save_btn.setObjectName("primary_button")
        save_btn.clicked.connect(self.accept)
        btn_box.addWidget(save_btn)

        layout.addLayout(btn_box)

    def _on_reset(self):
        reply = QMessageBox.question(
            self, "Reset Policy",
            "Are you sure you want to remove custom overrides and reset this policy to default?",
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.reset_requested = True
            self.accept()

    def get_updated_policy(self) -> MemberResourcePolicy:
        self._policy.max_connections = self.max_conns_spin.value()
        self._policy.max_concurrent_transfers = self.max_transfers_spin.value()
        self._policy.max_file_size = self.max_file_size_spin.value() * 1024 * 1024
        self._policy.session_timeout = self.session_timeout_spin.value()

        self._policy.allow_chat = self.chk_chat.isChecked()
        self._policy.allow_file_send = self.chk_file_send.isChecked()
        self._policy.allow_file_receive = self.chk_file_recv.isChecked()
        self._policy.allow_tcp_client = self.chk_tcp_client.isChecked()
        self._policy.allow_tcp_server = self.chk_tcp_server.isChecked()
        self._policy.allow_udp = self.chk_udp.isChecked()

        return self._policy


class EditMemberDialog(QDialog):
    """Dialog to edit an existing member's display name, optional password, or status."""

    def __init__(self, member: Member, parent=None):
        super().__init__(parent)
        self._member = member
        self.setWindowTitle(f"Edit Member: {member.username}")
        self.setMinimumWidth(380)
        from ui.themes import get_theme_manager
        get_theme_manager().apply_to(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        user_lbl = QLabel(member.username)
        user_lbl.setStyleSheet("font-weight: 700;")
        form.addRow("Username:", user_lbl)

        self.display_name_input = QLineEdit(member.display_name or member.username)
        form.addRow("Display Name:", self.display_name_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Leave empty to keep current password")
        form.addRow("New Password:", self.password_input)

        self.status_combo = QComboBox()
        self.status_combo.addItems(["ONLINE", "OFFLINE", "DISABLED"])
        idx = self.status_combo.findText((member.status or "OFFLINE").upper())
        if idx >= 0:
            self.status_combo.setCurrentIndex(idx)
        if member.username == "admin":
            self.status_combo.setEnabled(False)
        form.addRow("Account Status:", self.status_combo)

        layout.addLayout(form)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton("Save Changes")
        save_btn.setProperty("variant", "primary")
        save_btn.clicked.connect(self.accept)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)

    def get_data(self) -> dict:
        return {
            "display_name": self.display_name_input.text().strip(),
            "new_password": self.password_input.text(),
            "status": self.status_combo.currentText(),
        }


class LoginDialog(QDialog):
    """Application authentication dialog backed by MemberService."""

    def __init__(self, member_service, parent=None):
        super().__init__(parent)
        self._member_service = member_service
        self.authenticated_member: Optional[Member] = None
        self.session_token: Optional[str] = None

        self.setWindowTitle("LAN Connection Manager — Sign In")
        self.setMinimumWidth(400)
        self.setModal(True)

        from ui.themes import get_theme_manager
        theme_mgr = get_theme_manager()
        theme_mgr.apply_to(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        title = QLabel("LAN Connection Manager")
        title.setObjectName("sectionTitle")
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title)

        sub = QLabel("Sign in with your LAN member or administrator account.")
        sub.setProperty("role", "muted")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        form = QFormLayout()
        form.setSpacing(10)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("admin or user1")
        self.username_input.returnPressed.connect(self._attempt_login)
        form.addRow("Username:", self.username_input)

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Enter password")
        self.password_input.returnPressed.connect(self._attempt_login)
        form.addRow("Password:", self.password_input)

        layout.addLayout(form)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {theme_mgr.tokens.danger}; font-size: 12px;")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        hint = QLabel("Default seeded accounts: admin / admin123  or  user1 / user123")
        hint.setProperty("role", "muted")
        hint.setStyleSheet("font-size: 11px;")
        layout.addWidget(hint)

        btn_box = QHBoxLayout()
        btn_box.addStretch()

        cancel_btn = QPushButton("Exit")
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        self.login_btn = QPushButton("Sign In")
        self.login_btn.setProperty("variant", "primary")
        self.login_btn.setDefault(True)
        self.login_btn.clicked.connect(self._attempt_login)
        btn_box.addWidget(self.login_btn)
        layout.addLayout(btn_box)

    def _attempt_login(self) -> None:
        username = self.username_input.text().strip()
        password = self.password_input.text()
        if not username or not password:
            self.error_label.setText("Please enter both username and password.")
            self.error_label.show()
            return

        ok, msg, member, token = self._member_service.authenticate(
            username=username,
            password=password,
            ip_address="127.0.0.1",
        )
        if not ok or member is None:
            self.error_label.setText(msg)
            self.error_label.show()
            return

        self.authenticated_member = member
        self.session_token = token
        self.accept()
