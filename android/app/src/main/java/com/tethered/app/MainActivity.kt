package com.tethered.app

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.CompositionLocalProvider
import com.tethered.app.ui.LocalApp
import com.tethered.app.ui.LocalBand
import com.tethered.app.ui.Root
import com.tethered.app.ui.TetheredTheme

class MainActivity : ComponentActivity() {
    private val tethered get() = application as TetheredApplication

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        handle(intent)
        setContent {
            CompositionLocalProvider(LocalApp provides tethered.app, LocalBand provides tethered.band) {
                TetheredTheme { Root() }
            }
        }
    }

    // singleTask: invite links and the Sensor Bio sign-in hand-back arrive here while the app is open
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    private fun handle(intent: Intent?) {
        if (intent?.action == Intent.ACTION_VIEW) intent.data?.let { tethered.app.handle(it) }
    }
}
