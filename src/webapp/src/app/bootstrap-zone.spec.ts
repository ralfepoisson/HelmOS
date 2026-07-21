import 'zone.js';
import { describe, expect, it } from 'vitest';
import { NgZone } from '@angular/core';
import { TestBed } from '@angular/core/testing';

import { appConfig } from './app.config';

describe('Angular bootstrap zone wiring', () => {
  it('provides a working NgZone through the production application config', () => {
    TestBed.configureTestingModule({ providers: appConfig.providers });

    expect(TestBed.inject(NgZone)).toBeInstanceOf(NgZone);
  });
});
