from django import forms

from .models import FAQ


class FAQForm(forms.ModelForm):
    class Meta:
        model = FAQ
        fields = ("question", "answer", "keywords", "is_active")
        widgets = {"answer": forms.Textarea(attrs={"rows": 3})}
