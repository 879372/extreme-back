from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import ApiKeyViewSet, AppointmentViewSet, CategoriesView, EntryViewSet, MessageViewSet, RemindersView, SummaryView

router = DefaultRouter()
router.register("entries", EntryViewSet)
router.register("appointments", AppointmentViewSet)
router.register("messages", MessageViewSet)
router.register("api-keys", ApiKeyViewSet)
urlpatterns = [
    path("summary/", SummaryView.as_view()),
    path("reminders/", RemindersView.as_view()),
    path("categories/", CategoriesView.as_view()),
    *router.urls,
]
