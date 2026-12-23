"""Базовый класс таблиц основной базы."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Общий предок моделей журнала, каталога, чата и журнала событий."""

