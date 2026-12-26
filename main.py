from groq import Groq
import streamlit as st
import os
import pandas as pd
import time
from services.auth.login_wall import render_login_wall
from services.coaching.llm import LLMCoach
from services.coaching.tts import TextToSpeech
from services.coaching.voice_pipeline import VoicePipeline, autoplay_audio
from services.state.session_defaults import initial_session_defaults
from services.config.workout_config import EXERCISE_OPTIONS
from services.tracking.metrics import sync_metrics_update
from services.ui.style_loader import load_css, inject_local_font, inject_webrtc_styles
from services.persistence.exercise_repository import init_db
from streamlit_webrtc import webrtc_streamer, WebRtcMode
from services.vision.exercise_video_processor import VideoProcessorClass
from services.persistence.exercise_repository import get_users_exercises

def main():
    st.set_page_config(
        page_icon="🏋️‍♀️",
        page_title="AI Real-time GYM Coach",
        initial_sidebar_state="expanded",
        layout="wide"
    )

    load_css(os.path.join(os.getcwd(), "static", "style.css"))
    inject_local_font(os.path.join(os.getcwd(), "static", "AdobeClean.otf"), "AdobeClean")
    
    init_db()

    if not render_login_wall():
        return 

    initial_session_defaults()

    if "voice_pipeline" not in st.session_state:
        try:
            api_key = os.environ.get("GROQ_API_KEY", "")

            if not api_key and hasattr(st, "secrets") and "GROQ_API_KEY" in st.secrets:
                api_key = st.secrets["GROQ_API_KEY"]
            
            groq_client = Groq(api_key=api_key)
            llm_coach = LLMCoach(groq_client)
            tts = TextToSpeech()
            st.session_state.voice_pipeline = VoicePipeline(llm_coach, tts)
        except Exception as e:
            st.session_state.voice_pipeline = None

    workout_started = st.session_state.get("workout_started", False)

    with st.sidebar:
        st.title("🏋️‍♂️ Your AI Coach")

        if st.session_state.username:
            st.caption(f"👤 Login as {st.session_state.username}")

        st.divider()

        st.subheader("Workout Plan")

        if not workout_started:
            plan_exercise = st.selectbox("Exercise", options=EXERCISE_OPTIONS, key="plan_exercise")

            plan_sets = st.number_input("Sets", min_value=0, max_value=50, key="plan_sets", step=1)

            plan_reps = st.number_input("Reps per Set", min_value=0, max_value=50, key="plan_reps", step=1)

            st.markdown("")

            start_session_button = st.button("Start Workout", width="stretch", key="start_session_button")

            if start_session_button:
                st.session_state.exercise_type = plan_exercise
                st.session_state.target_sets = int(plan_sets)
                st.session_state.reps_per_set = int(plan_reps)
                st.session_state.reps = 0
                st.session_state.workout_started = True
                st.session_state.set_cycle_started_at = time.time()
                st.session_state.last_saved_sets_completed = 0

                if st.session_state.voice_pipeline:
                    result = st.session_state.voice_pipeline.process_event(
                        event="workout_started",
                        exercise=plan_exercise,
                        metrics={}
                    )
                    
                    if result:
                        st.session_state.audio_to_play, st.session_state.coach_feedback = result

                st.session_state.last_notified_sets_completed = 0
                st.session_state.last_notified_workout_complete = False
                st.rerun()
        else:
            exercise = st.session_state.get("exercise_type")
            sets = st.session_state.get("target_sets")
            reps = st.session_state.get("reps_per_set")

            st.info(f"**{exercise}** -- {sets} Sets / {reps} Reps")

            end_session_button = st.button("End Workout", key="end_session_button", width="stretch")

            if end_session_button:
                st.session_state.workout_started = False
                
                if st.session_state.voice_pipeline:
                    result = st.session_state.voice_pipeline.process_event(
                        event="workout_completed",
                        exercise=exercise,
                        metrics={}
                    )
                    if result:
                        st.session_state.audio_to_play, st.session_state.coach_feedback = result

                st.rerun()

    st.markdown(
        """
        <div class="dashboard-header">
            <div class="dashboard-eyebrow">YOUR PERSONAL TRAINING SPACE</div>
            <h1>AI Gym Coach</h1>
            <p>Real-time form feedback, rep tracking, and coaching that keeps you moving.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.get("audio_to_play"):
        autoplay_audio(st.session_state.audio_to_play)

    if st.session_state.get("coach_feedback"):
        st.success(f"🤖 **Coach:** {st.session_state.coach_feedback}")
        
    if not workout_started:
        st.markdown(
            """
            <div class="empty-workout">
                <div class="empty-workout-icon">🏋️</div>
                <div class="dashboard-eyebrow">READY WHEN YOU ARE</div>
                <h2>Build your next workout</h2>
                <p>Choose an exercise, set your targets, and your coach will take it from there.</p>
                <div class="workout-steps">
                    <span><b>01</b> Choose exercise</span>
                    <span><b>02</b> Set your targets</span>
                    <span><b>03</b> Start training</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    else:
        exercise = st.session_state.get("exercise_type")
        total_reps = st.session_state.get("reps")
        current_set_reps = st.session_state.get("current_set_reps")
        reps_per_set = st.session_state.get("reps_per_set")
        sets_completed = st.session_state.get("sets_completed")
        target_sets = st.session_state.get("target_sets")

        st.markdown("### Workout progress")
        progress_columns = st.columns(3)
        progress_columns[0].metric("Total reps", total_reps)
        progress_columns[1].metric("Current set", f"{current_set_reps} / {reps_per_set}")
        progress_columns[2].metric("Sets completed", f"{sets_completed} / {target_sets}")

        camera_column, metrics_column = st.columns([1.7, 1], gap="large")
        with camera_column:
            st.markdown("### Live form check")
            context = webrtc_streamer(
                key="exercise-analysis",
                mode=WebRtcMode.SENDRECV,
                video_processor_factory=VideoProcessorClass,
                rtc_configuration={"iceServers": [{"urls": ["stun:stun.l.google.com:19302"]}]},
                media_stream_constraints={
                    "video": True,
                    "audio": False
                },
                async_processing=True
            )
            sync_metrics_update(context)

        with metrics_column:
            st.markdown("### Form metrics")
            if exercise == "Squats":
                st.metric("Knee angle", f"{st.session_state.knee_angle}°")
                st.metric("Back angle", f"{st.session_state.back_angle}°")
                st.metric("Depth status", st.session_state.depth_status)
            elif exercise == "Push-ups":
                st.metric("Elbow angle", f"{st.session_state.elbow_angle}°")
                st.metric("Body alignment", st.session_state.body_alignment)
                st.metric("Hip position", st.session_state.hip_status)
            elif exercise == "Bicep Curls (Dumbbell)":
                st.metric("Elbow angle", f"{st.session_state.elbow_angle}°")
                st.metric("Shoulder stability", st.session_state.shoulder_status)
                st.metric("Swing detection", st.session_state.swing_status)
            elif exercise == "Shoulder Press":
                st.metric("Elbow angle", f"{st.session_state.elbow_angle}°")
                st.metric("Arm extension", st.session_state.extension_status)
                st.metric("Back arch", st.session_state.back_arch_status)
            elif exercise == "Lunges":
                st.metric("Front knee angle", f"{st.session_state.front_knee_angle}°")
                st.metric("Torso angle", f"{st.session_state.torso_angle}°")
                st.metric("Balance status", st.session_state.balance_status)

        if context.state.playing:
            time.sleep(0.25)
            st.rerun()

        inject_webrtc_styles()
    
    st.divider()

    st.markdown("### Workout history")
    st.caption("A snapshot of your completed training sessions.")

    user_id = st.session_state.get("user_id", 0)

    if isinstance(user_id, int):
        history_rows = get_users_exercises(user_id)

        df_arr = [
            {
                "Exercise": row["exercise_name"],
                "Reps": row["reps"],
                "Sets": row["sets"],
                "Time (sec)": row["time"],
                "Date": row["created_at"]
            }
            for row in history_rows
        ]

        df = pd.DataFrame(df_arr)

        if not df.empty:
            df["Date"] = pd.to_datetime(df["Date"]).dt.date
            agg_df = df.groupby(["Exercise", "Date"]).agg(
                {
                    'Reps': 'sum',
                    "Sets": 'sum',
                    "Time (sec)": 'sum'
                }
            ).reset_index()
            st.dataframe(agg_df, hide_index=True, width="stretch")
        else:
            st.info("No workout history found.")

if __name__ == "__main__":
    main()