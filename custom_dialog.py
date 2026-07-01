"""
Custom styled dialogs for POE1 Flask Bot GUI.
Modern, themed dialogs that match the application design.
"""

import customtkinter as ctk
from typing import Literal, Optional


class CustomDialog:
    """Custom styled dialog that matches the application theme."""
    
    def __init__(
        self,
        parent,
        title: str,
        message: str,
        dialog_type: Literal["info", "warning", "error", "question"] = "info",
        buttons: Literal["ok", "ok_cancel", "yes_no"] = "ok",
        colors: Optional[dict] = None
    ):
        self.parent = parent
        self.title = title
        self.message = message
        self.dialog_type = dialog_type
        self.buttons = buttons
        self.result = None
        
        # Default colors (dark purple theme). Merge any provided colors on top
        # so callers that omit some keys (e.g. "info") don't trigger KeyError.
        default_colors = {
            "primary": "#6C5CE7",
            "primary_hover": "#5B4CD6",
            "bg_dark": "#1a1a2e",
            "bg_card": "#2b3447",
            "text": "#ffffff",
            "text_secondary": "#b8b8d1",
            "success": "#00D9A3",
            "warning": "#FFA500",
            "danger": "#FF4757",
            "info": "#6C5CE7"
        }
        self.colors = {**default_colors, **(colors or {})}
        
        # Icon and color based on dialog type
        self.type_config = {
            "info": {"icon": "ℹ️", "color": self.colors["info"]},
            "warning": {"icon": "⚠️", "color": self.colors["warning"]},
            "error": {"icon": "❌", "color": self.colors["danger"]},
            "question": {"icon": "❓", "color": self.colors["primary"]}
        }
        
        self.dialog = None
        
    def show(self) -> Optional[bool]:
        """Show the dialog and return the result."""
        self.dialog = ctk.CTkToplevel(self.parent)
        self.dialog.title(self.title)
        self.dialog.configure(fg_color=self.colors["bg_dark"])
        
        self._create_content()
        
        self.dialog.update_idletasks()

        # Auto-size based on content, with min/max bounds
        width = 450
        # Calculate height based on message length (rough estimate)
        msg_lines = self.message.count('\n') + 1
        base_height = 180  # Header + buttons
        line_height = 18
        height = min(500, max(220, base_height + msg_lines * line_height))

        if self.parent:
            x = self.parent.winfo_x() + (self.parent.winfo_width() // 2) - (width // 2)
            y = self.parent.winfo_y() + (self.parent.winfo_height() // 2) - (height // 2)
        else:
            x = (self.dialog.winfo_screenwidth() // 2) - (width // 2)
            y = (self.dialog.winfo_screenheight() // 2) - (height // 2)

        self.dialog.geometry(f"{width}x{height}+{x}+{y}")
        self.dialog.resizable(False, False)
        self.dialog.transient(self.parent)
        self.dialog.grab_set()
        self.dialog.wait_window()
        
        return self.result
    
    def _create_content(self):
        """Create dialog content."""
        config = self.type_config[self.dialog_type]
        
        main_frame = ctk.CTkFrame(self.dialog, fg_color=self.colors["bg_card"], corner_radius=15)
        main_frame.pack(fill="both", expand=True, padx=15, pady=15)
        
        # Header with icon
        header_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        header_frame.pack(fill="x", padx=20, pady=(20, 10))
        
        icon_label = ctk.CTkLabel(header_frame, text=config["icon"], font=("Segoe UI", 28), text_color=config["color"])
        icon_label.pack(side="left", padx=(0, 12))
        
        title_label = ctk.CTkLabel(header_frame, text=self.title, font=("Segoe UI", 16, "bold"), text_color=self.colors["text"])
        title_label.pack(side="left")
        
        # Message - use scrollable textbox for long messages
        msg_lines = self.message.count('\n') + 1
        if msg_lines > 6:
            # Use scrollable textbox for long messages
            msg_textbox = ctk.CTkTextbox(
                main_frame, font=("Segoe UI", 12), fg_color="transparent",
                text_color=self.colors["text_secondary"], wrap="word",
                height=min(200, msg_lines * 18), activate_scrollbars=True
            )
            msg_textbox.insert("1.0", self.message)
            msg_textbox.configure(state="disabled")  # Read-only
            msg_textbox.pack(fill="both", expand=True, padx=20, pady=10)
        else:
            # Use simple label for short messages
            msg_label = ctk.CTkLabel(
                main_frame, text=self.message, font=("Segoe UI", 12),
                text_color=self.colors["text_secondary"], wraplength=400, justify="left"
            )
            msg_label.pack(fill="x", padx=20, pady=10)
        
        # Buttons
        btn_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=(10, 20), side="bottom")
        
        if self.buttons == "ok":
            ctk.CTkButton(btn_frame, text="OK", command=self._on_ok, fg_color=self.colors["primary"],
                          hover_color=self.colors["primary_hover"], width=100, height=36).pack(side="right")
            self.dialog.bind("<Return>", lambda e: self._on_ok())
        elif self.buttons == "yes_no":
            ctk.CTkButton(btn_frame, text="No", command=self._on_no, fg_color=self.colors["bg_dark"],
                          hover_color="#3d4555", width=100, height=36).pack(side="right", padx=(10, 0))
            ctk.CTkButton(btn_frame, text="Yes", command=self._on_yes, fg_color=self.colors["success"],
                          hover_color="#00B386", width=100, height=36).pack(side="right")
            self.dialog.bind("<Return>", lambda e: self._on_yes())
            self.dialog.bind("<Escape>", lambda e: self._on_no())
    
    def _on_ok(self):
        self.result = True
        self.dialog.destroy()
    
    def _on_yes(self):
        self.result = True
        self.dialog.destroy()
    
    def _on_no(self):
        self.result = False
        self.dialog.destroy()


# Convenience functions
def show_info(parent, title: str, message: str, colors: Optional[dict] = None) -> bool:
    return CustomDialog(parent, title, message, "info", "ok", colors).show()

def show_warning(parent, title: str, message: str, colors: Optional[dict] = None) -> bool:
    return CustomDialog(parent, title, message, "warning", "ok", colors).show()

def show_error(parent, title: str, message: str, colors: Optional[dict] = None) -> bool:
    return CustomDialog(parent, title, message, "error", "ok", colors).show()

def ask_yes_no(parent, title: str, message: str, colors: Optional[dict] = None) -> Optional[bool]:
    return CustomDialog(parent, title, message, "question", "yes_no", colors).show()
