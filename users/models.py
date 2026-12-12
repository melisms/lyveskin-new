from django.db import models
from django.contrib.auth.models import User
from item.models import Item

def user_profile_upload_to(instance, filename):
        return f"users/{instance.user_id}/{filename}"

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    profile_picture = models.ImageField(upload_to=user_profile_upload_to, default='default_profile.png')
    favorites = models.ManyToManyField(Item, related_name='favorited_by', blank=True)
    email_verified = models.BooleanField(default=False)

    def __str__(self):
        return self.user.username
