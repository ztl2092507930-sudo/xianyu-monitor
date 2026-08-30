package io.trae.xianyu.ui.nav

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.List
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import io.trae.xianyu.data.SessionManager
import io.trae.xianyu.ui.screens.AboutScreen
import io.trae.xianyu.ui.screens.LoginScreen
import io.trae.xianyu.ui.screens.MatchesStreamScreen
import io.trae.xianyu.ui.screens.SettingsScreen
import io.trae.xianyu.ui.screens.TaskEditScreen
import io.trae.xianyu.ui.screens.TaskListScreen

object Routes {
    const val LOGIN = "login"
    const val TASKS = "tasks"
    const val TASK_EDIT = "task_edit?taskId={taskId}"
    const val MATCHES = "matches"
    const val SETTINGS = "settings"
    const val ABOUT = "about"

    fun taskEdit(taskId: Long): String = "task_edit?taskId=$taskId"
}

private data class BottomItem(val route: String, val label: String, val icon: androidx.compose.ui.graphics.vector.ImageVector)

@Composable
fun AppNavHost() {
    val navController = rememberNavController()

    var startDestination by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {
        val token = SessionManager.getToken()
        startDestination = if (token.isNullOrBlank()) Routes.LOGIN else Routes.TASKS
    }

    val currentBackStack by navController.currentBackStackEntryAsState()
    val currentRoute = currentBackStack?.destination?.route
    val showBottomBar = currentRoute in setOf(Routes.TASKS, Routes.MATCHES, Routes.SETTINGS, Routes.ABOUT)

    val start = startDestination
    if (start == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        }
        return
    }

    val bottomItems = listOf(
        BottomItem(Routes.TASKS, "任务", Icons.Filled.List),
        BottomItem(Routes.MATCHES, "匹配", Icons.Filled.Notifications),
        BottomItem(Routes.SETTINGS, "设置", Icons.Filled.Settings),
        BottomItem(Routes.ABOUT, "关于", Icons.Filled.Info)
    )

    Scaffold(
        bottomBar = {
            if (showBottomBar) {
                NavigationBar {
                    bottomItems.forEach { item ->
                        NavigationBarItem(
                            selected = currentRoute == item.route,
                            onClick = {
                                navController.navigate(item.route) {
                                    popUpTo(navController.graph.findStartDestination().id) {
                                        saveState = true
                                    }
                                    launchSingleTop = true
                                    restoreState = true
                                }
                            },
                            icon = { Icon(item.icon, contentDescription = item.label) },
                            label = { Text(item.label) }
                        )
                    }
                }
            }
        }
    ) { padding ->
        NavHost(
            navController = navController,
            startDestination = start,
            modifier = Modifier.padding(padding)
        ) {
            composable(Routes.LOGIN) {
                LoginScreen(
                    onLoggedIn = {
                        navController.navigate(Routes.TASKS) {
                            popUpTo(Routes.LOGIN) { inclusive = true }
                        }
                    }
                )
            }
            composable(Routes.TASKS) {
                TaskListScreen(
                    onCreate = { navController.navigate(Routes.taskEdit(-1)) },
                    onEdit = { id -> navController.navigate(Routes.taskEdit(id)) },
                    onLogout = {
                        navController.navigate(Routes.LOGIN) {
                            popUpTo(navController.graph.findStartDestination().id) { inclusive = true }
                        }
                    }
                )
            }
            composable(
                route = Routes.TASK_EDIT,
                arguments = listOf(navArgument("taskId") {
                    type = NavType.LongType
                    defaultValue = -1L
                })
            ) { backStackEntry ->
                val taskId = backStackEntry.arguments?.getLong("taskId") ?: -1L
                TaskEditScreen(
                    taskId = taskId,
                    onSaved = { navController.popBackStack() },
                    onCancel = { navController.popBackStack() }
                )
            }
            composable(Routes.MATCHES) {
                MatchesStreamScreen()
            }
            composable(Routes.SETTINGS) {
                SettingsScreen(
                    onAbout = { navController.navigate(Routes.ABOUT) },
                    onLogout = {
                        navController.navigate(Routes.LOGIN) {
                            popUpTo(navController.graph.findStartDestination().id) { inclusive = true }
                        }
                    }
                )
            }
            composable(Routes.ABOUT) {
                AboutScreen()
            }
        }
    }
}
