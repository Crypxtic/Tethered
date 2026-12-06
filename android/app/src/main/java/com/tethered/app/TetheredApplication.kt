package com.tethered.app

import android.app.Application
import com.tethered.app.band.BandManager

class TetheredApplication : Application() {
    lateinit var app: AppModel
        private set
    lateinit var band: BandManager
        private set

    override fun onCreate() {
        super.onCreate()
        // Sensor Bio SDK first (docs: initialize once at the top of Application.onCreate).
        BandManager.initializeSdk(this)
        app = AppModel(this)
        band = BandManager(app, this)
        app.bootstrap()
    }
}
