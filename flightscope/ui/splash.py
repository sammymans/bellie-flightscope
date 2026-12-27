"""Brief startup screen. The first frame also doubles as the Pi boot image."""
import time

import pygame

from .aircraft import NAVY, WHITE, YELLOW, symbol
from .widgets import text, fit_text


class SplashScreen:
    HOLD_S = 1.6

    def __init__(self, app):
        self.app = app
        self.t0 = time.time()

    def handle(self, e):
        if e.type == pygame.MOUSEBUTTONDOWN:
            self.app.replace(self.app.make_main())

    def update(self, dt):
        if time.time() - self.t0 > self.HOLD_S:
            self.app.replace(self.app.make_main())

    def draw(self, s, up=None):
        s.fill(NAVY)
        if up is None:
            up = time.time() - self.t0
        title = fit_text(self.app.cfg.splash_title, 54, 730, weight="black")
        text(s, title, 54, WHITE, (400, 263), "center", weight="black")
        x = 400 + round(475 * (min(1, up / self.HOLD_S) ** 3))
        for i in range(5, 800, 12):
            if i < x - 38:
                pygame.draw.circle(s, (66, 89, 110), (i, 179), 2)
        jet = symbol(90, 60, YELLOW)
        s.blit(jet, jet.get_rect(center=(x, 179)))
