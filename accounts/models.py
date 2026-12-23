from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLES = [
        ("student", "Student"),
        ("teacher", "Teacher"),
        ("admin", "Administrator"),
        ("guardian", "Guardian"),
    ]
    role = models.CharField(max_length=10, choices=ROLES, default="student")
    is_simulated = models.BooleanField(
        "simulated account", default=False, help_text="Demonstration data, not a genuine user"
    )

    def save(self, *args, **kwargs):
        # The administrator role and superuser rights always go together, so Django Admin works for them.
        if self.is_superuser or self.role == "admin":
            self.role = "admin"
            self.is_staff = self.is_superuser = True
        super().save(*args, **kwargs)

    def __str__(self):
        name = self.get_full_name() or self.username
        return f"{name} (simulated)" if self.is_simulated else name
