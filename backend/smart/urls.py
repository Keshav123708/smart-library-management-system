from django.urls import path

from . import views

urlpatterns = [
    path('assistant/chat/', views.AssistantChatView.as_view(), name='assistant-chat'),
    path('assistant/history/', views.AssistantHistoryView.as_view(), name='assistant-history'),
    path('smart/recommend-seats/', views.RecommendSeatsView.as_view(), name='recommend-seats'),
    path('smart/books/search/', views.BookSearchView.as_view(), name='book-search'),
    path('smart/books/<int:pk>/similar/', views.SimilarBooksView.as_view(), name='book-similar'),
    path('smart/insights/', views.InsightsView.as_view(), name='insights'),
    path('smart/insights/tip/', views.StudyTipView.as_view(), name='study-tip'),
    path('smart/admin/brief/', views.AdminBriefView.as_view(), name='admin-brief'),
    path('smart/issues/', views.IssueListView.as_view(), name='issues'),
    path('smart/issues/<int:pk>/', views.IssueDetailView.as_view(), name='issue-detail'),
]
