from django.apps import AppConfig


class SmartConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'smart'
    verbose_name = 'Smart features — AI assistant, recommendations, issues'

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from library.models import Book

        from . import booksearch

        def _invalidate(**kwargs):
            booksearch.invalidate()

        post_save.connect(_invalidate, sender=Book, dispatch_uid='smart-book-index-save')
        post_delete.connect(_invalidate, sender=Book, dispatch_uid='smart-book-index-delete')
